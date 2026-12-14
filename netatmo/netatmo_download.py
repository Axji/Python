"""Lädt Messwerte der Netatmo-Wetterstation (inkl. Regen- und Windmesser) und der Netatmo-Heizung (Räume, Thermostat).

Ablage (CSV pro Monat, Zeit in lokaler Zeit, Werte im 30-Minuten-Raster):
  daten/station/<Modul>/JJJJ-MM.csv      Temperatur, Luftfeuchtigkeit, CO2, Luftdruck, Lärm, Regen, Wind
  daten/heizung/<Raum>/JJJJ-MM.csv       Raumtemperatur und Solltemperatur
  daten/heizung/<Thermostat>/JJJJ-MM.csv Heizzeit (Sekunden Brenner an pro 30 Minuten)
  daten/tageswerte/<Modul>/JJJJ.csv      pro abgeschlossenem Tag: Mittel, Minimum und Maximum mit Uhrzeit
                                         (Temperatur, Feuchte, CO2, Luftdruck, Lärm, je nach Modul; Regen als Tagessumme).
                                         Beim ersten Lauf ganzer Verlauf ab Installation der Station.
  daten/batterie/<Modul>/JJJJ.csv        Batterie (%, mV), Funksignal, Firmware, letzte Meldung: eine Zeile pro Tag
                                         (Momentaufnahme beim Lauf, die API hat keinen Verlauf dafür)
und eine Kopie auf dem NAS unter /mnt/nas/home/Daten/netatmo/.

Jede Messreihe wird ab dem letzten gespeicherten Zeitpunkt weitergeladen. Fehlende Tage (Server aus) werden also nachgeholt.
Beim allerersten Lauf werden die letzten START_TAGE Tage geladen, mit --seit JJJJ-MM-TT auch mehr.

Zugang: config.ini neben diesem Skript (siehe config.ini.beispiel). Netatmo erneuert den Refresh-Token bei jedem Abruf,
der neue wird in token.json gespeichert. Beide Dateien sind in .gitignore und dürfen nie ins (öffentliche) Repo.

Aufruf:
  python3 netatmo/netatmo_download.py                 neue Werte laden
  python3 netatmo/netatmo_download.py --seit 2022-01-01   (einmalig) Verlauf ab einem Datum nachladen
  python3 netatmo/netatmo_download.py --geraete       nur die gefundenen Geräte und Module anzeigen
  python3 netatmo/netatmo_download.py --nur-batterien nur den Batteriestand speichern (eine API-Anfrage, für den
                                                      6-Stunden-Job im Monitoring)

Exit-Code 0 = alles OK, 1 = mindestens eine Messreihe oder die NAS-Kopie ist fehlgeschlagen (der Rest ist trotzdem gespeichert).
"""
import argparse
import configparser
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from persoenliche_daten.ablage import lese_csv, nas_abgleich, sperre, zusammenfuehren  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent
DATEN = BASE_DIR / "daten"
CONFIG = BASE_DIR / "config.ini"
TOKEN = BASE_DIR / "token.json"
API = "https://api.netatmo.com"
SKALA = "30min"
SCHRITT = timedelta(minutes=30)
START_TAGE = 30
MAX_WERTE = 1024  # Grenze der API pro Abfrage
NACHLADE_PAUSE_S = 8  # mit --seit: max. 450 Anfragen pro Stunde (Grenze von Netatmo: 500)

# Messgrössen je Modultyp (Wetterstation) für getmeasure
STATION_TYPEN = {
    "NAMain": ["Temperature", "Humidity", "CO2", "Pressure", "Noise"],  # Innenmodul (Basis)
    "NAModule1": ["Temperature", "Humidity"],  # Aussenmodul
    "NAModule2": ["WindStrength", "WindAngle", "GustStrength", "GustAngle"],  # Windmesser
    "NAModule3": ["sum_rain"],  # Regenmesser (mm pro 30 Min)
    "NAModule4": ["Temperature", "Humidity", "CO2"],  # zusätzliches Innenmodul
}
# Tageswerte (getmeasure mit scale=1day): Kürzel der API -> (Mittelwert-Typ, Spaltenname, Einheit)
TAGES_GROESSEN = {"temp": ("Temperature", "temperatur", "c"), "hum": ("Humidity", "feuchte", "pct"),
                  "co2": ("CO2", "co2", "ppm"), "pressure": ("Pressure", "luftdruck", "hpa"),
                  "noise": ("Noise", "laerm", "db")}
TAGES_TYPEN = {"NAMain": ["temp", "hum", "co2", "pressure", "noise"], "NAModule1": ["temp", "hum"],
               "NAModule4": ["temp", "hum", "co2"], "NAModule3": []}  # Regenmesser: nur Tagessumme
HEIZ_TYPEN = {"NATherm1", "NRV", "OTM", "BNS", "BNTH"}  # Thermostat, Ventil, Opentherm, Smarther: Raum hat Heizdaten
SPALTEN = {"Temperature": "temperatur_c", "Humidity": "feuchte_pct", "CO2": "co2_ppm", "Pressure": "luftdruck_hpa",
           "Noise": "laerm_db", "WindStrength": "wind_kmh", "WindAngle": "windrichtung_grad", "GustStrength": "boeen_kmh",
           "GustAngle": "boeenrichtung_grad", "sum_rain": "regen_mm", "temperature": "temperatur_c",
           "sp_temperature": "soll_c", "sum_boiler_on": "heizung_an_s"}


class NetatmoFehler(Exception):
    pass


class Netatmo:
    def __init__(self):
        cfg = configparser.ConfigParser(interpolation=None)
        if not cfg.read(CONFIG, encoding="utf-8") or "netatmo" not in cfg:
            raise NetatmoFehler(f"{CONFIG} fehlt (Vorlage: config.ini.beispiel)")
        self.client_id = cfg["netatmo"]["client_id"].strip()
        self.client_secret = cfg["netatmo"]["client_secret"].strip()
        token = json.loads(TOKEN.read_text()) if TOKEN.exists() else {}
        self.refresh_token = token.get("refresh_token") or cfg["netatmo"].get("refresh_token", "").strip()
        if not self.refresh_token:
            raise NetatmoFehler("Kein refresh_token in config.ini oder token.json")
        self.access_token = None
        self.anfragen = 0
        self.pause_s = 0.0  # beim Nachladen > 0, damit die Grenze von 500 Anfragen pro Stunde hält

    def anmelden(self):
        r = requests.post(f"{API}/oauth2/token", timeout=30, data={
            "grant_type": "refresh_token", "refresh_token": self.refresh_token,
            "client_id": self.client_id, "client_secret": self.client_secret})
        if r.status_code != 200:
            raise NetatmoFehler(f"Anmeldung fehlgeschlagen ({r.status_code}): {r.text[:300]}")
        d = r.json()
        self.access_token = d["access_token"]
        self.refresh_token = d.get("refresh_token", self.refresh_token)
        TOKEN.write_text(json.dumps({"refresh_token": self.refresh_token, "erneuert": datetime.now().isoformat()}))
        TOKEN.chmod(0o600)

    def get(self, pfad, **params):
        for versuch in range(3):
            if self.anfragen and self.pause_s:
                time.sleep(self.pause_s)
            self.anfragen += 1
            r = requests.get(f"{API}/api/{pfad}", params=params, timeout=60,
                             headers={"Authorization": f"Bearer {self.access_token}"})
            if r.status_code == 200:
                return r.json()["body"]
            if r.status_code in (429, 500, 502, 503) and versuch < 2:
                time.sleep(20 * (versuch + 1))
                continue
            raise NetatmoFehler(f"{pfad}: HTTP {r.status_code} {r.text[:300]}")


def name_fuer_ordner(text):
    text = unicodedata.normalize("NFC", text.strip())  # Netatmo liefert Umlaute teils zerlegt (u + ¨)
    return re.sub(r"[^\w-]+", "_", text).strip("_") or "unbenannt"


def letzter_zeitpunkt(ordner: Path):
    dateien = sorted(ordner.glob("*.csv"))
    if not dateien:
        return None
    zeilen = dateien[-1].read_text(encoding="utf-8").strip().splitlines()
    return datetime.fromisoformat(zeilen[-1].split(",")[0]) if len(zeilen) > 1 else None


def speichern(ordner: Path, werte: dict[int, list], typen: list[str]) -> int:
    """werte = {unix_zeit: [wert je typ]} -> CSV pro Monat. Gibt die Anzahl neuer Zeilen zurück."""
    pro_monat = {}
    for ts, vals in werte.items():
        zeit = datetime.fromtimestamp(int(ts))
        zeile = {"zeit": zeit.isoformat(timespec="minutes")}
        zeile.update({SPALTEN.get(t, t): v for t, v in zip(typen, vals)})
        pro_monat.setdefault(f"{zeit:%Y-%m}", []).append(zeile)
    return sum(zusammenfuehren(ordner / f"{monat}.csv", zeilen, "zeit") for monat, zeilen in pro_monat.items())


def tages_spalten(modul_typ: str):
    """Typen und Spaltennamen für die Tageswerte eines Moduls. Gibt (Typen, Spalten) zurück."""
    typen, spalten = [], []
    for g in TAGES_TYPEN[modul_typ]:
        mittel, name, einheit = TAGES_GROESSEN[g]
        typen += [mittel, f"min_{g}", f"date_min_{g}", f"max_{g}", f"date_max_{g}"]
        spalten += [f"{name}_mittel_{einheit}", f"{name}_min_{einheit}", f"{name}_min_zeit",
                    f"{name}_max_{einheit}", f"{name}_max_zeit"]
    if modul_typ == "NAModule3":
        typen, spalten = ["sum_rain"], ["regen_mm"]
    return typen, spalten


def lade_tageswerte(api: Netatmo, ordner: Path, params: dict, modul_typ: str, seit: datetime | None,
                    installiert: datetime) -> int:
    """Lädt die Tageswerte bis gestern: ab `seit` (falls angegeben), sonst ab dem zuletzt gespeicherten Tag (der wird
    neu geladen, falls er beim letzten Lauf unvollständig war), bei einer neuen Reihe ab der Installation. CSV pro Jahr, Schlüssel = Datum. Gibt die Anzahl neuer Zeilen zurück."""
    typen, spalten = tages_spalten(modul_typ)
    dateien = sorted(ordner.glob("*.csv"))
    zeilen = lese_csv(dateien[-1]) if dateien else []
    beginn = seit or (datetime.fromisoformat(zeilen[-1]["datum"]) if zeilen else installiert)
    beginn = beginn.replace(hour=0, minute=0, second=0, microsecond=0)
    ende = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)  # heute ist noch nicht fertig
    neu = 0
    while beginn < ende:
        bis = min(beginn + timedelta(days=MAX_WERTE), ende)
        werte = api.get("getmeasure", scale="1day", type=",".join(typen), date_begin=int(beginn.timestamp()),
                        date_end=int(bis.timestamp()) - 1, limit=MAX_WERTE, optimize="false", real_time="false",
                        **params) or {}
        pro_jahr = {}
        for ts, vals in werte.items():
            tag = datetime.fromtimestamp(int(ts)).date()  # die API setzt den Tag auf 12:00 Ortszeit
            if all(v is None for v in vals):
                continue
            zeile = {"datum": tag.isoformat()}
            for spalte, v in zip(spalten, vals):
                if spalte.endswith("_zeit") and v is not None:
                    v = datetime.fromtimestamp(int(v)).isoformat(timespec="minutes")
                zeile[spalte] = v
            pro_jahr.setdefault(tag.year, []).append(zeile)
        neu += sum(zusammenfuehren(ordner / f"{jahr}.csv", z, "datum") for jahr, z in pro_jahr.items())
        if api.pause_s or bis - beginn > timedelta(days=60):
            print(f"  Tageswerte {ordner.name}: bis {bis:%Y-%m-%d}", flush=True)
        beginn = bis
    return neu


def speichere_batterien(module: list[dict]) -> int:
    """Momentaufnahme der batteriebetriebenen Module (alles ausser der Basis) als Zeile des heutigen Tages.
    Ein zweiter Lauf am selben Tag ersetzt die Zeile. Gibt die Anzahl neuer oder geänderter Zeilen zurück."""
    jetzt = datetime.now()
    neu = 0
    for mod in module:
        if "battery_percent" not in mod and "battery_vp" not in mod:
            continue
        name = mod.get("module_name") or mod.get("type")
        gesehen = mod.get("last_seen")
        zeile = {"datum": f"{jetzt:%Y-%m-%d}", "abgefragt": jetzt.isoformat(timespec="minutes"),
                 "modul": name, "typ": mod.get("type"), "batterie_pct": mod.get("battery_percent"),
                 "batterie_mv": mod.get("battery_vp"), "funk": mod.get("rf_status"),  # 90 = schwach, 60 = sehr gut
                 "erreichbar": int(bool(mod.get("reachable"))), "firmware": mod.get("firmware"),
                 "letzte_meldung": datetime.fromtimestamp(gesehen).isoformat(timespec="minutes") if gesehen else None}
        neu += zusammenfuehren(DATEN / "batterie" / name_fuer_ordner(name) / f"{jetzt:%Y}.csv", [zeile], "datum")
    return neu


def lade_reihe(api: Netatmo, ordner: Path, seit: datetime | None, abfrage) -> int:
    """Lädt eine Messreihe in Blöcken von MAX_WERTE Werten: ab `seit` (falls angegeben), sonst ab dem letzten
    gespeicherten Zeitpunkt, bei einer neuen Reihe ab START_TAGE Tagen zurück."""
    letzt = letzter_zeitpunkt(ordner)
    beginn = seit or (letzt + timedelta(seconds=1) if letzt else datetime.now() - timedelta(days=START_TAGE))
    ende = datetime.now()
    neu = 0
    while beginn < ende:
        bis = min(beginn + SCHRITT * MAX_WERTE, ende)
        werte, typen = abfrage(int(beginn.timestamp()), int(bis.timestamp()))
        if werte:
            neu += speichern(ordner, werte, typen)
        if api.pause_s:
            print(f"  {ordner.name}: bis {bis:%Y-%m-%d}", flush=True)
        beginn = bis
    return neu


def nur_batterien(api: Netatmo) -> int:
    """Nur die Momentaufnahme der Batterien (getstationsdata) speichern und aufs NAS kopieren."""
    try:
        module = [m for dev in api.get("getstationsdata").get("devices", []) for m in dev.get("modules", [])]
        print(f"Batterien: {speichere_batterien(module)} neue Werte")
        for mod in module:
            print(f"  {mod.get('module_name')}: {mod.get('battery_percent')} % ({mod.get('battery_vp')} mV)")
    except (NetatmoFehler, requests.RequestException, OSError) as e:
        print(f"FEHLER: Batterien: {e}")
        return 1
    kopiert, nas_fehler = nas_abgleich(DATEN, "netatmo")
    print(f"{api.anfragen} API-Anfragen, {kopiert} Datei(en) aufs NAS kopiert")
    if nas_fehler:
        print(f"FEHLER: {nas_fehler}")
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seit", help="Verlauf ab diesem Datum laden (JJJJ-MM-TT)")
    ap.add_argument("--geraete", action="store_true", help="nur Geräte und Module anzeigen")
    ap.add_argument("--nur-batterien", action="store_true", help="nur den Batteriestand der Module speichern")
    args = ap.parse_args()
    lock = sperre(BASE_DIR)
    if lock is None:
        print("Ein anderer Lauf ist noch aktiv (z.B. Nachladen), dieser Lauf wird übersprungen.")
        return 0
    seit = datetime.fromisoformat(args.seit) if args.seit else None

    try:
        api = Netatmo()
        api.anmelden()
    except (NetatmoFehler, requests.RequestException) as e:
        print(f"FEHLER: {e}")
        return 1

    if args.nur_batterien:
        return nur_batterien(api)

    reihen = []  # (Bezeichnung, Ordner, Abfragefunktion)
    fehler = []
    batterie_module = []
    tagesreihen = []  # (Bezeichnung, Ordner, Parameter, Modultyp, Installationsdatum)
    try:
        for dev in api.get("getstationsdata").get("devices", []):
            batterie_module += dev.get("modules", [])
            for mod in [dev, *dev.get("modules", [])]:
                typen = STATION_TYPEN.get(mod.get("type"))
                if not typen:
                    continue
                name = mod.get("module_name") or mod.get("type")
                params = {"device_id": dev["_id"]}
                if mod is not dev:
                    params["module_id"] = mod["_id"]
                reihen.append((f"Station {name} ({mod['type']})", DATEN / "station" / name_fuer_ordner(name),
                               lambda b, e, p=params, t=typen: (api.get(
                                   "getmeasure", scale=SKALA, type=",".join(t), date_begin=b, date_end=e,
                                   limit=MAX_WERTE, optimize="false", real_time="false", **p) or {}, t)))
                if mod.get("type") in TAGES_TYPEN:
                    installiert = datetime.fromtimestamp(dev.get("date_setup") or time.time() - START_TAGE * 86400)
                    tagesreihen.append((f"Tageswerte {name}", DATEN / "tageswerte" / name_fuer_ordner(name),
                                        params, mod["type"], installiert))
    except NetatmoFehler as e:
        fehler.append(f"Wetterstation: {e}")
    try:
        for home in api.get("homesdata").get("homes", []):
            for room in home.get("rooms", []):
                if not any(m.get("room_id") == room["id"] and m.get("type") in HEIZ_TYPEN for m in home.get("modules", [])):
                    continue
                t = ["temperature", "sp_temperature"]
                reihen.append((f"Raum {room['name']}", DATEN / "heizung" / name_fuer_ordner(room["name"]),
                               lambda b, e, h=home["id"], r=room["id"], t=t: (api.get(
                                   "getroommeasure", home_id=h, room_id=r, scale=SKALA, type=",".join(t), date_begin=b,
                                   date_end=e, limit=MAX_WERTE, optimize="false", real_time="false") or {}, t)))
            for mod in home.get("modules", []):
                if mod.get("type") != "NATherm1" or not mod.get("bridge"):
                    continue
                name = mod.get("name") or "Thermostat"
                t = ["sum_boiler_on"]
                reihen.append((f"Heizzeit {name}", DATEN / "heizung" / name_fuer_ordner(f"Heizzeit_{name}"),
                               lambda b, e, d=mod["bridge"], m=mod["id"], t=t: (api.get(
                                   "getmeasure", device_id=d, module_id=m, scale=SKALA, type=",".join(t), date_begin=b,
                                   date_end=e, limit=MAX_WERTE, optimize="false", real_time="false") or {}, t)))
    except NetatmoFehler as e:
        fehler.append(f"Heizung: {e}")

    if args.geraete:
        for bez, ordner, _ in reihen:
            print(f"{bez:40} -> {ordner.relative_to(BASE_DIR)}")
        for bez, ordner, *_ in tagesreihen:
            print(f"{bez:40} -> {ordner.relative_to(BASE_DIR)}")
        for mod in batterie_module:
            print(f"Batterie {mod.get('module_name')}: {mod.get('battery_percent')} % ({mod.get('battery_vp')} mV)")
        return 0

    try:
        print(f"Batterien: {speichere_batterien(batterie_module)} neue Werte")
    except OSError as e:
        fehler.append(f"Batterien: {e}")

    if seit:
        api.pause_s = NACHLADE_PAUSE_S
    for bez, ordner, abfrage in reihen:
        try:
            neu = lade_reihe(api, ordner, seit, abfrage)
            print(f"{bez}: {neu} neue Werte")
        except (NetatmoFehler, requests.RequestException) as e:
            fehler.append(f"{bez}: {e}")

    for bez, ordner, params, modul_typ, installiert in tagesreihen:
        try:
            neu = lade_tageswerte(api, ordner, params, modul_typ, seit, installiert)
            print(f"{bez}: {neu} neue Tage")
        except (NetatmoFehler, requests.RequestException) as e:
            fehler.append(f"{bez}: {e}")

    kopiert, nas_fehler = nas_abgleich(DATEN, "netatmo") if DATEN.exists() else (0, "")
    if nas_fehler:
        fehler.append(nas_fehler)
    print(f"{len(reihen)} Messreihen, {api.anfragen} API-Anfragen, {kopiert} Datei(en) aufs NAS kopiert")
    for f in fehler:
        print(f"FEHLER: {f}")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())

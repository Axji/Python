"""Lädt alle Messungen der Withings-Waage (Gewicht, Körperzusammensetzung, Puls usw.) über die Withings Public API.

Ablage (CSV pro Jahr, eine Zeile pro Messung, Zeit in lokaler Zeit):
  daten/messungen/JJJJ.csv
und eine Kopie auf dem NAS unter /mnt/nas/home/Daten/withings/.

Der erste Lauf holt die ganze Historie. Danach werden nur Messungen geladen, die seit dem letzten Lauf neu sind oder
geändert wurden (Stand in daten/stand.json). Mit --alles wird die ganze Historie noch einmal geladen.

Zugang: config.ini neben diesem Skript (siehe config.ini.beispiel). Einmalig mit withings_freigabe.py den Zugriff
erlauben, das erzeugt token.json. Withings erneuert den Refresh-Token bei jedem Abruf, der neue wird in token.json
gespeichert. Beide Dateien sind in .gitignore und dürfen nie ins (öffentliche) Repo.

Aufruf:
  python3 withings/withings_download.py           neue und geänderte Messungen laden
  python3 withings/withings_download.py --alles   ganze Historie neu laden

Danach baut gewicht_report.py die Gewichtsseite für den lokalen Webserver (/var/www/monitoring/gewicht.html).

Exit-Code 0 = alles OK, 1 = Abruf, Gewichtsseite oder NAS-Kopie fehlgeschlagen.
"""
import argparse
import configparser
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from persoenliche_daten.ablage import nas_abgleich, sperre, zusammenfuehren  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent
DATEN = BASE_DIR / "daten"
STAND = DATEN / "stand.json"
CONFIG = BASE_DIR / "config.ini"
TOKEN = BASE_DIR / "token.json"
API = "https://wbsapi.withings.net"
AUTH_URL = "https://account.withings.com/oauth2_user/authorize2"
SCOPE = "user.metrics"

# Messtypen der Withings-API (meastype) -> Spaltenname. Unbekannte Typen landen als "typ_<nummer>" in der CSV.
TYPEN = {
    1: "gewicht_kg", 4: "groesse_m", 5: "fettfreie_masse_kg", 6: "fettanteil_pct", 8: "fettmasse_kg",
    9: "blutdruck_dia_mmhg", 10: "blutdruck_sys_mmhg", 11: "puls_bpm", 12: "temperatur_c", 54: "spo2_pct",
    71: "koerpertemperatur_c", 73: "hauttemperatur_c", 76: "muskelmasse_kg", 77: "wasser_kg", 88: "knochenmasse_kg",
    91: "pulswellengeschwindigkeit_ms", 122: "nerven_gesundheit_ecs", 123: "vo2max", 155: "gefaessalter",
    167: "nerven_gesundheit", 168: "extrazellulaeres_wasser_kg", 169: "intrazellulaeres_wasser_kg",
    170: "viszeralfett", 226: "grundumsatz_kcal", 227: "stoffwechselalter",
}


class WithingsFehler(Exception):
    pass


def lade_config() -> configparser.SectionProxy:
    cfg = configparser.ConfigParser(interpolation=None)
    if not cfg.read(CONFIG, encoding="utf-8") or "withings" not in cfg:
        raise WithingsFehler(f"{CONFIG} fehlt (Vorlage: config.ini.beispiel)")
    return cfg["withings"]


def token_anfordern(cfg, **daten) -> dict:
    """OAuth2-Token holen (Code eintauschen oder erneuern) und token.json sofort schreiben: der alte Refresh-Token
    ist danach ungültig."""
    r = requests.post(f"{API}/v2/oauth2", timeout=30, data={
        "action": "requesttoken", "client_id": cfg["client_id"].strip(),
        "client_secret": cfg["client_secret"].strip(), **daten})
    r.raise_for_status()
    antwort = r.json()
    if antwort.get("status") != 0:
        raise WithingsFehler(f"Token-Anfrage abgelehnt (status {antwort.get('status')}): {antwort.get('error', '')}")
    body = antwort["body"]
    TOKEN.write_text(json.dumps({"refresh_token": body["refresh_token"], "userid": body.get("userid"),
                                 "erneuert": datetime.now().isoformat(timespec="seconds")}))
    TOKEN.chmod(0o600)
    return body


class Withings:
    def __init__(self):
        self.cfg = lade_config()
        if not TOKEN.exists():
            raise WithingsFehler("token.json fehlt: einmalig withings_freigabe.py ausführen")
        refresh = json.loads(TOKEN.read_text())["refresh_token"]
        self.access_token = token_anfordern(self.cfg, grant_type="refresh_token", refresh_token=refresh)["access_token"]
        self.anfragen = 0

    def post(self, pfad, **daten) -> dict:
        for versuch in range(3):
            self.anfragen += 1
            r = requests.post(f"{API}/{pfad}", data=daten, timeout=60,
                              headers={"Authorization": f"Bearer {self.access_token}"})
            antwort = r.json() if r.status_code == 200 else {}
            status = antwort.get("status")
            if status == 0:
                return antwort["body"]
            if (r.status_code in (429, 500, 502, 503) or status in (601, 2554)) and versuch < 2:  # 601 = zu viele Anfragen
                time.sleep(20 * (versuch + 1))
                continue
            raise WithingsFehler(f"{pfad}: HTTP {r.status_code}, status {status}: {antwort.get('error') or r.text[:300]}")


def messungen_laden(api: Withings, seit: int) -> tuple[list[dict], int]:
    """Alle Messgruppen, die seit `seit` (Unix-Zeit, 0 = alle) neu sind oder geändert wurden. Gibt (Gruppen,
    Serverzeit der Abfrage) zurück; die Serverzeit ist der Stand für den nächsten Lauf."""
    gruppen, offset, updatetime = [], None, None
    while True:
        daten = {"action": "getmeas", "category": 1, "lastupdate": seit}
        if offset:
            daten["offset"] = offset
        body = api.post("measure", **daten)
        updatetime = updatetime or body.get("updatetime")
        gruppen += body.get("measuregrps", [])
        if not body.get("more"):
            return gruppen, int(updatetime or time.time())
        offset = body.get("offset")


def als_zeile(gruppe: dict) -> dict:
    zeit = datetime.fromtimestamp(gruppe["date"])
    zeile = {"zeit": zeit.isoformat(timespec="seconds"), "messung_id": gruppe["grpid"],
             "geraet": gruppe.get("deviceid") or "", "manuell": 1 if gruppe.get("attrib") in (2, 4) else 0}
    for m in gruppe.get("measures", []):
        spalte = TYPEN.get(m["type"], f"typ_{m['type']}")
        zeile[spalte] = round(m["value"] * 10 ** m["unit"], 4)
    return zeile


def speichern(gruppen: list[dict]) -> int:
    pro_jahr = {}
    for g in gruppen:
        zeile = als_zeile(g)
        pro_jahr.setdefault(zeile["zeit"][:4], []).append(zeile)
    ordner = DATEN / "messungen"
    return sum(zusammenfuehren(ordner / f"{jahr}.csv", zeilen, "zeit") for jahr, zeilen in pro_jahr.items())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alles", action="store_true", help="ganze Historie neu laden")
    args = ap.parse_args()
    lock = sperre(BASE_DIR)
    if lock is None:
        print("Ein anderer Lauf ist noch aktiv, dieser Lauf wird übersprungen.")
        return 0

    fehler = []
    try:
        api = Withings()
        stand = json.loads(STAND.read_text()) if STAND.exists() and not args.alles else {}
        gruppen, updatetime = messungen_laden(api, stand.get("lastupdate", 0))
        neu = speichern(gruppen)
        DATEN.mkdir(parents=True, exist_ok=True)
        STAND.write_text(json.dumps({"lastupdate": updatetime,
                                     "lauf": datetime.now().isoformat(timespec="seconds")}))
        print(f"{len(gruppen)} Messungen abgerufen, {neu} neu oder geändert, {api.anfragen} API-Anfragen")
    except (WithingsFehler, requests.RequestException, ValueError, KeyError) as e:
        fehler.append(str(e))

    if not fehler:
        from gewicht_report import erstellen  # Gewichtsseite für den lokalen Webserver
        if seite_fehler := erstellen():
            fehler.append(seite_fehler)

    kopiert, nas_fehler = nas_abgleich(DATEN, "withings") if DATEN.exists() else (0, "")
    if nas_fehler:
        fehler.append(nas_fehler)
    print(f"{kopiert} Datei(en) aufs NAS kopiert")
    for f in fehler:
        print(f"FEHLER: {f}")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())

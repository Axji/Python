"""Lädt persönliche Daten aus Garmin Connect: Tageswerte, Schlaf, Aktivitäten (inkl. FIT-Dateien) und Gewicht/Körperwerte.

Garmin hat keine offizielle API für Privatpersonen. Genutzt wird die Library garminconnect (läuft in garmin/.venv),
angemeldet mit den Tokens aus garmin_login.py (garmin/.tokens/, nie ins Repo).

Ablage (lokal in garmin/daten/, Kopie auf dem NAS unter /mnt/nas/home/Daten/garmin/):
  tageswerte/JJJJ-MM.csv          eine Zeile pro Tag: Schritte, Ruhepuls, Kalorien, Stress, Body Battery, Intensitätsminuten ...
  schlaf/JJJJ-MM.csv              eine Zeile pro Nacht: Dauer, Phasen, Schlafscore, Atmung, HRV
  gewicht/JJJJ-MM.csv             eine Zeile pro Messung: Gewicht, BMI, Körperfett, Muskel- und Knochenmasse
  aktivitaeten/JJJJ-MM.csv        eine Zeile pro Aktivität: Art, Distanz, Dauer, Puls, Höhenmeter, Kalorien ...
  aktivitaeten/fit/JJJJ/<Datum>_<ID>.fit   Originaldatei der Uhr
  roh/JJJJ/JJJJ-MM-TT.json        vollständige Antworten von Garmin pro Tag (falls später weitere Felder gebraucht werden)

Geladen wird ab dem letzten gespeicherten Tag; die letzten NACHLADE_TAGE Tage werden jedes Mal neu geholt, weil die Uhr
manchmal erst später synchronisiert. Beim ersten Lauf START_TAGE Tage zurück, mit --seit JJJJ-MM-TT auch mehr.

Aufruf:
  garmin/.venv/bin/python garmin/garmin_download.py
  garmin/.venv/bin/python garmin/garmin_download.py --seit 2020-01-01     (einmalig) Verlauf nachladen

Exit-Code 0 = alles OK, 1 = Anmeldung, ein Tag/Teil oder die NAS-Kopie ist fehlgeschlagen (der Rest ist gespeichert).
"""
import argparse
import io
import json
import sys
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from garminconnect import Garmin
from garminconnect.exceptions import GarminConnectConnectionError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from persoenliche_daten.ablage import nas_abgleich, sperre, zusammenfuehren  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent
DATEN = BASE_DIR / "daten"
TOKEN_DIR = BASE_DIR / ".tokens"
START_TAGE = 30
NACHLADE_TAGE = 3
PAUSE_S = 1.0  # zwischen Abfragen, damit Garmin nicht drosselt
SCHLAF_PAUSE = {"fehler": 0, "bis": None}  # Schlafabfrage aussetzen, wenn es keine Schlafdaten gibt

TAGESWERTE = {  # Spalte: Feld in get_stats()
    "schritte": "totalSteps", "schrittziel": "dailyStepGoal", "distanz_m": "totalDistanceMeters",
    "kalorien_total": "totalKilocalories", "kalorien_aktiv": "activeKilocalories", "kalorien_grundumsatz": "bmrKilocalories",
    "ruhepuls": "restingHeartRate", "puls_min": "minHeartRate", "puls_max": "maxHeartRate",
    "stress_mittel": "averageStressLevel", "stress_max": "maxStressLevel",
    "body_battery_max": "bodyBatteryHighestValue", "body_battery_min": "bodyBatteryLowestValue",
    "body_battery_geladen": "bodyBatteryChargedValue", "body_battery_verbraucht": "bodyBatteryDrainedValue",
    "intensitaet_moderat_min": "moderateIntensityMinutes", "intensitaet_hoch_min": "vigorousIntensityMinutes",
    "stockwerke_hoch": "floorsAscended", "spo2_mittel": "averageSpo2", "atmung_mittel": "avgWakingRespirationValue",
}
SCHLAF = {  # Spalte: Feld in dailySleepDTO
    "schlaf_s": "sleepTimeSeconds", "tief_s": "deepSleepSeconds", "leicht_s": "lightSleepSeconds",
    "rem_s": "remSleepSeconds", "wach_s": "awakeSleepSeconds", "atmung_mittel": "averageRespirationValue",
    "spo2_mittel": "averageSpO2Value", "stress_mittel": "avgSleepStress",
}
AKTIVITAET = {  # Spalte: Feld in get_activities_by_date()
    "name": "activityName", "distanz_m": "distance", "dauer_s": "duration", "bewegt_s": "movingDuration",
    "hoehenmeter_auf": "elevationGain", "hoehenmeter_ab": "elevationLoss", "puls_mittel": "averageHR", "puls_max": "maxHR",
    "kalorien": "calories", "tempo_mittel_ms": "averageSpeed", "schritte": "steps",
    "trainingseffekt_aerob": "aerobicTrainingEffect", "trainingseffekt_anaerob": "anaerobicTrainingEffect",
}


def monat(d: str) -> str:
    return d[:7]


def speichere_monatlich(ordner: Path, zeilen: list[dict], schluessel: str) -> int:
    pro_monat = {}
    for z in zeilen:
        z = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in z.items()}  # 3.2999999523 -> 3.3
        pro_monat.setdefault(monat(z[schluessel]), []).append(z)
    return sum(zusammenfuehren(ordner / f"{m}.csv", zz, schluessel) for m, zz in pro_monat.items())


def letzter_tag() -> date | None:
    dateien = sorted((DATEN / "tageswerte").glob("*.csv"))
    if not dateien:
        return None
    zeilen = dateien[-1].read_text(encoding="utf-8").strip().splitlines()
    return date.fromisoformat(zeilen[-1].split(",")[0]) if len(zeilen) > 1 else None


def ms_zu_zeit(ms):
    return datetime.fromtimestamp(ms / 1000).isoformat(timespec="minutes") if ms else ""


def lade_tag(garmin: Garmin, tag: str) -> tuple[dict, dict | None]:
    stats = garmin.get_stats(tag) or {}
    time.sleep(PAUSE_S)
    schlaf = {}
    if SCHLAF_PAUSE["bis"] is None or tag > SCHLAF_PAUSE["bis"]:
        try:
            schlaf = garmin.get_sleep_data(tag) or {}
            SCHLAF_PAUSE["fehler"] = 0
        except GarminConnectConnectionError:
            # Garmin antwortet für Tage ohne Schlafaufzeichnung (z.B. alte Uhren) mit Fehler 500. Der Tag zählt trotzdem;
            # nach 3 solchen Tagen in Folge wird Schlaf 30 Tage lang nicht mehr abgefragt (spart je 4 Wiederholungen).
            SCHLAF_PAUSE["fehler"] += 1
            if SCHLAF_PAUSE["fehler"] >= 3:
                SCHLAF_PAUSE["bis"] = (date.fromisoformat(tag) + timedelta(days=30)).isoformat()
                SCHLAF_PAUSE["fehler"] = 0
        time.sleep(PAUSE_S)
    roh = DATEN / "roh" / tag[:4] / f"{tag}.json"
    roh.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"stats": stats, "schlaf": schlaf}, ensure_ascii=False, indent=1)
    if not roh.exists() or roh.read_text(encoding="utf-8") != text:  # unverändert nicht neu schreiben (sonst neue NAS-Kopie)
        roh.write_text(text, encoding="utf-8")

    tageswerte = {"datum": tag, **{k: stats.get(f) for k, f in TAGESWERTE.items()}}
    dto = schlaf.get("dailySleepDTO") or {}
    nacht = None
    if dto.get("sleepTimeSeconds"):
        score = ((dto.get("sleepScores") or {}).get("overall") or {}).get("value")
        nacht = {"datum": tag, "einschlafen": lokal_ms_zu_zeit(dto.get("sleepStartTimestampLocal")),
                 "aufwachen": lokal_ms_zu_zeit(dto.get("sleepEndTimestampLocal")),
                 "schlafscore": score, "hrv_nacht": schlaf.get("avgOvernightHrv"),
                 "ruhepuls": schlaf.get("restingHeartRate"), **{k: dto.get(f) for k, f in SCHLAF.items()}}
    return tageswerte, nacht


def lokal_ms_zu_zeit(ms):
    """Garmins *Local-Zeitstempel sind die lokale Uhrzeit, als wäre sie UTC: also als UTC lesen, ohne umzurechnen."""
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M") if ms else ""


def lade_aktivitaeten(garmin: Garmin, von: str, bis: str) -> tuple[int, int]:
    akt = garmin.get_activities_by_date(von, bis) or []
    zeilen = []
    fit_neu = 0
    for a in akt:
        start = (a.get("startTimeLocal") or "").replace(" ", "T")[:16]
        if not start:
            continue
        zeilen.append({"start": start, "id": a.get("activityId"),
                       "art": (a.get("activityType") or {}).get("typeKey"), **{k: a.get(f) for k, f in AKTIVITAET.items()}})
        fit = DATEN / "aktivitaeten" / "fit" / start[:4] / f"{start[:10]}_{a['activityId']}.fit"
        if not fit.exists():
            daten = garmin.download_activity(a["activityId"], dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
            time.sleep(PAUSE_S)
            fit.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zipfile.ZipFile(io.BytesIO(daten)) as z:
                    name = next((n for n in z.namelist() if n.lower().endswith(".fit")), z.namelist()[0])
                    fit.write_bytes(z.read(name))
            except zipfile.BadZipFile:
                fit.write_bytes(daten)
            fit_neu += 1
    return speichere_monatlich(DATEN / "aktivitaeten", zeilen, "start"), fit_neu


def lade_gewicht(garmin: Garmin, von: str, bis: str) -> int:
    liste = (garmin.get_body_composition(von, bis) or {}).get("dateWeightList") or []
    def g(v):  # Gramm -> kg
        return round(v / 1000, 2) if v else None

    zeilen = [{"zeit": ms_zu_zeit(w.get("date") or w.get("timestampGMT")), "gewicht_kg": g(w.get("weight")),
               "bmi": w.get("bmi"), "koerperfett_pct": w.get("bodyFat"), "wasser_pct": w.get("bodyWater"),
               "muskelmasse_kg": g(w.get("muscleMass")), "knochenmasse_kg": g(w.get("boneMass")),
               "quelle": w.get("sourceType")} for w in liste]
    return speichere_monatlich(DATEN / "gewicht", [z for z in zeilen if z["zeit"]], "zeit")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seit", help="ab diesem Datum laden (JJJJ-MM-TT)")
    args = ap.parse_args()
    lock = sperre(BASE_DIR)
    if lock is None:
        print("Ein anderer Lauf ist noch aktiv (z.B. Nachladen), dieser Lauf wird übersprungen.")
        return 0

    heute = date.today()
    if args.seit:
        start = date.fromisoformat(args.seit)
    else:
        letzt = letzter_tag()
        start = letzt - timedelta(days=NACHLADE_TAGE) if letzt else heute - timedelta(days=START_TAGE)
    bis = heute - timedelta(days=1)  # heute ist noch nicht vollständig

    if not TOKEN_DIR.exists():
        print(f"FEHLER: keine Garmin-Anmeldung ({TOKEN_DIR} fehlt). Einmal garmin_login.py im Terminal ausführen.")
        return 1
    try:
        garmin = Garmin()
        garmin.login(str(TOKEN_DIR))
    except Exception as e:  # Library wirft je nach Fall verschiedene Fehler
        print(f"FEHLER: Anmeldung mit gespeicherten Tokens fehlgeschlagen ({type(e).__name__}: {e}). "
              "garmin_login.py im Terminal erneut ausführen.")
        return 1

    fehler = []
    tage, naechte = [], []
    neu_tage = neu_schlaf = geladen = in_folge = 0
    tag = start
    while tag <= bis:
        try:
            t, n = lade_tag(garmin, tag.isoformat())
            tage.append(t)
            geladen += 1
            in_folge = 0
            if n:
                naechte.append(n)
        except Exception as e:
            fehler.append(f"{tag}: {type(e).__name__}: {e}")
            in_folge += 1
            if in_folge >= 5:
                fehler.append("Abbruch nach 5 Fehlern in Folge")
                break
        tag += timedelta(days=1)
        if tag.day == 1 or tag > bis:  # monatlich speichern, damit bei einem Abbruch nichts verloren geht
            neu_tage += speichere_monatlich(DATEN / "tageswerte", tage, "datum")
            neu_schlaf += speichere_monatlich(DATEN / "schlaf", naechte, "datum")
            tage, naechte = [], []
            if args.seit and tag.day == 1:
                print(f"  {tag - timedelta(days=1):%Y-%m} gespeichert", flush=True)
    neu_tage += speichere_monatlich(DATEN / "tageswerte", tage, "datum")
    neu_schlaf += speichere_monatlich(DATEN / "schlaf", naechte, "datum")
    print(f"Tageswerte {start}..{bis}: {geladen} Tage geladen, {neu_tage} neu/geändert; Schlaf: {neu_schlaf} neu/geändert")

    try:
        neu_akt, neu_fit = lade_aktivitaeten(garmin, start.isoformat(), heute.isoformat())
        print(f"Aktivitäten: {neu_akt} neu/geändert, {neu_fit} FIT-Datei(en) neu")
    except Exception as e:
        fehler.append(f"Aktivitäten: {type(e).__name__}: {e}")
    try:
        print(f"Gewicht: {lade_gewicht(garmin, start.isoformat(), heute.isoformat())} neu/geändert")
    except Exception as e:
        fehler.append(f"Gewicht: {type(e).__name__}: {e}")

    try:  # erneuerte Tokens sichern, damit die Anmeldung lange gültig bleibt
        garmin.client.dump(str(TOKEN_DIR))
    except Exception as e:
        fehler.append(f"Tokens speichern: {type(e).__name__}: {e}")

    kopiert, nas_fehler = nas_abgleich(DATEN, "garmin") if DATEN.exists() else (0, "")
    if nas_fehler:
        fehler.append(nas_fehler)
    print(f"{kopiert} Datei(en) aufs NAS kopiert")
    for f in fehler:
        print(f"FEHLER: {f}")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())

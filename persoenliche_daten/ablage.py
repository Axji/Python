"""Gemeinsame Ablage für Garmin- und Netatmo-Daten: CSV-Dateien pro Monat lokal und eine Kopie auf dem NAS.

Lokal:  <Projektordner>/daten/...          (z.B. ~/dev/python/netatmo/daten)
NAS:    /mnt/nas/home/Daten/<quelle>/...    (Umgebungsvariable PERSOENLICHE_DATEN_NAS überschreibt /mnt/nas/home/Daten)

Die NAS-Kopie wird bei jedem Lauf vollständig abgeglichen: Kopiert wird jede lokale Datei, die auf dem NAS fehlt, dort eine
andere Grösse hat oder sich lokal seit der letzten Kopie geändert hat. Welche Version schon kopiert ist, steht in
.nas_abgleich.json neben dem lokalen Datenordner (die Änderungszeit auf dem NAS taugt dafür nicht: SMB setzt sie beim
verzögerten Schliessen neu). War das NAS einmal nicht erreichbar, holt der nächste Lauf alles nach.
"""
import csv
import fcntl
import json
import os
import shutil
from pathlib import Path

NAS_DATEN = Path(os.environ.get("PERSOENLICHE_DATEN_NAS", "/mnt/nas/home/Daten"))


def lese_csv(pfad: Path) -> list[dict]:
    if not pfad.exists():
        return []
    with open(pfad, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def schreibe_csv(pfad: Path, zeilen: list[dict], schluessel: str) -> None:
    """Schreibt die Zeilen sortiert nach `schluessel`. Spalten = alle vorkommenden Felder, Schlüssel zuerst."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    spalten = [schluessel] + sorted({k for z in zeilen for k in z} - {schluessel})
    tmp = pfad.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=spalten, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(zeilen, key=lambda z: z[schluessel]))
    tmp.replace(pfad)


def zusammenfuehren(pfad: Path, neue: list[dict], schluessel: str) -> int:
    """Fügt neue Zeilen in eine CSV-Datei ein (gleicher Schlüssel = ersetzen). Gibt die Anzahl neuer/geänderter Zeilen zurück."""
    alt = {z[schluessel]: z for z in lese_csv(pfad)}
    geaendert = 0
    for z in neue:
        z = {k: "" if v is None else str(v) for k, v in z.items()}
        if alt.get(z[schluessel]) != z:
            alt[z[schluessel]] = {**alt.get(z[schluessel], {}), **z}
            geaendert += 1
    if geaendert:
        schreibe_csv(pfad, list(alt.values()), schluessel)
    return geaendert


def nas_abgleich(lokal: Path, quelle: str) -> tuple[int, str]:
    """Kopiert geänderte Dateien von `lokal` nach NAS_DATEN/quelle. Gibt (Anzahl kopiert, Fehlertext oder '') zurück."""
    if not NAS_DATEN.is_dir():
        return 0, f"NAS-Ordner {NAS_DATEN} nicht erreichbar, Kopie folgt beim nächsten Lauf"
    ziel = NAS_DATEN / quelle
    stand_datei = lokal.parent / ".nas_abgleich.json"
    try:
        stand = json.loads(stand_datei.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stand = {}
    kopiert = 0
    try:
        for datei in sorted(p for p in lokal.rglob("*") if p.is_file() and p.suffix != ".tmp"):
            rel = str(datei.relative_to(lokal))
            z = ziel / rel
            s = datei.stat()
            version = [s.st_size, s.st_mtime_ns]
            if stand.get(rel) == version and z.exists() and z.stat().st_size == s.st_size:
                continue
            z.parent.mkdir(parents=True, exist_ok=True)
            tmp = z.with_name(z.name + ".tmp")
            shutil.copyfile(datei, tmp)
            tmp.replace(z)
            stand[rel] = version
            kopiert += 1
    finally:
        stand_datei.write_text(json.dumps(stand, indent=0), encoding="utf-8")
    return kopiert, ""


def sperre(projekt: Path):
    """Verhindert zwei gleichzeitige Läufe (z.B. Nachladen und täglicher Job). Gibt das offene Lock-File zurück
    (bis zum Prozessende behalten) oder None, wenn schon ein Lauf aktiv ist."""
    f = open(projekt / ".lauf.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f

#!/usr/bin/env python3
"""
filme_aufraeumen.py

Holt Videodateien aus Unterordnern in den Hauptordner, benennt sie vorher
nach dem Schema "Titel (Jahr) Qualität.ext" um und löscht danach den
Unterordner.

Ablauf pro Unterordner:
  1. Videodateien suchen (auch verschachtelt), Samples ignorieren.
  2. Nur wenn genau EIN grosses Hauptvideo vorhanden ist, geht es weiter.
  3. Namensvorschläge aus Ordner- und Dateinamen erzeugen, du wählst aus.
  4. Datei in den Hauptordner verschieben (gleiches Laufwerk = sofort,
     sonst Kopie + Prüfung der Dateigrösse).
  5. Unterordner löschen.

Aufruf:
  python filme_aufraeumen.py "D:\\Filme"            # interaktiv
  python filme_aufraeumen.py "D:\\Filme" --dry-run  # nur anzeigen, nichts ändern
  python filme_aufraeumen.py "D:\\Filme" --keep-subs # Untertitel (.srt) mitnehmen

Benötigt nur Python 3.12+ (keine zusätzlichen Pakete).
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import shutil
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------

VIDEO_EXT = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".mpg", ".mpeg",
             ".ts", ".m2ts", ".webm", ".flv", ".vob"}
SUB_EXT = {".srt", ".sub", ".idx", ".ass", ".ssa"}

# Dateien kleiner als das gelten nie als Hauptvideo
MIN_MAIN_SIZE_MB = 100
# Ein weiteres Video zählt nur als "zweites Hauptvideo", wenn es mindestens
# diesen Anteil der Grösse des grössten Videos hat (sonst: Sample/Extra)
SECOND_VIDEO_RATIO = 0.3

# Namensschema. Platzhalter: {title}, {year}, {quality}
NAME_PATTERN_FULL = "{title} ({year}) {quality}"
NAME_PATTERN_NO_QUALITY = "{title} ({year})"

MAX_YEAR = datetime.date.today().year + 1

QUALITY_MAP = {"4k": "2160p", "uhd": "2160p"}

YEAR_RE = re.compile(r"(?<!\d)(19[0-9]\d|20[0-4]\d)(?!\d)")
QUALITY_RE = re.compile(r"\b(2160p|1440p|1080p|720p|576p|480p|4k|uhd)\b", re.I)
SAMPLE_RE = re.compile(r"(^|[\W_])sample([\W_]|$)", re.I)
INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


# --------------------------------------------------------------------------
# Namen parsen
# --------------------------------------------------------------------------

@dataclass
class ParsedName:
    title: str | None
    year: str | None
    quality: str | None


def _clean(text: str) -> str:
    """Punkte/Unterstriche zu Leerzeichen, eckige Klammern (Release-Gruppen
    wie [YTS.MX]) entfernen, Mehrfach-Leerzeichen zusammenfassen."""
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"[._]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_name(raw: str) -> ParsedName:
    # Qualität zuerst suchen (sie steht oft in eckigen Klammern: [1080p])
    q_raw = QUALITY_RE.search(re.sub(r"[._\[\]]+", " ", raw))
    quality = None
    if q_raw:
        quality = q_raw.group(1).lower()
        quality = QUALITY_MAP.get(quality, quality)

    text = _clean(raw)
    q = QUALITY_RE.search(text)

    # Letzte plausible Jahreszahl, die nicht ganz am Anfang steht
    # ("2001 A Space Odyssey 1968" -> 1968, "1917 2019" -> 2019,
    #  "Blade Runner 2049" -> kein Jahr, da in der Zukunft)
    year = None
    title_end = None
    for m in YEAR_RE.finditer(text):
        if m.start() > 0 and int(m.group(1)) <= MAX_YEAR:
            year, title_end = m.group(1), m.start()
    if year is None:
        title_end = q.start() if q else len(text)

    title = text[:title_end]
    title = re.sub(r"[\s(\-–]+$", "", title).strip(" -–()")
    if title and title == title.lower():
        title = title.title()
    return ParsedName(title or None, year, quality)


def build_name(p: ParsedName, with_quality: bool = True) -> str | None:
    if not p.title or not p.year:
        return None
    if with_quality and p.quality:
        name = NAME_PATTERN_FULL.format(title=p.title, year=p.year, quality=p.quality)
    else:
        name = NAME_PATTERN_NO_QUALITY.format(title=p.title, year=p.year)
    return sanitize(name)


def sanitize(name: str) -> str:
    name = INVALID_CHARS_RE.sub("", name)
    return re.sub(r"\s+", " ", name).strip(" .")


def suggestions(folder_name: str, file_stem: str) -> list[str]:
    """Vorschläge, beste zuerst: Ordner (ergänzt durch Datei), Ordner, Datei."""
    pf, pv = parse_name(folder_name), parse_name(file_stem)
    merged = ParsedName(pf.title or pv.title, pf.year or pv.year,
                        pf.quality or pv.quality)
    candidates = [build_name(merged), build_name(pf), build_name(pv),
                  build_name(merged, with_quality=False)]
    result: list[str] = []
    for c in candidates:
        if c and c not in result:
            result.append(c)
    return result


# --------------------------------------------------------------------------
# Dateisystem
# --------------------------------------------------------------------------

def find_main_video(folder: Path, min_size: int = MIN_MAIN_SIZE_MB * 1024 * 1024) -> tuple[Path | None, str]:
    """Gibt (Hauptvideo, Grund) zurück. Hauptvideo ist None, wenn der Ordner
    übersprungen werden soll."""
    videos = []
    for f in folder.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in VIDEO_EXT:
            continue
        rel_parts = f.relative_to(folder).parts
        if any(SAMPLE_RE.search(part) for part in rel_parts):
            continue  # Sample-Datei oder Datei im Ordner "Sample"
        videos.append((f.stat().st_size, f))

    if not videos:
        return None, "kein Video gefunden"
    videos.sort(reverse=True)
    biggest_size, biggest = videos[0]
    if biggest_size < min_size:
        return None, f"grösstes Video nur {biggest_size / 1e6:.0f} MB"
    others = [f for s, f in videos[1:] if s >= biggest_size * SECOND_VIDEO_RATIO]
    if others:
        return None, f"{len(others) + 1} grosse Videos (z.B. mehrteilig/Serie)"
    return biggest, ""


def find_subtitles(folder: Path) -> list[Path]:
    return [f for f in folder.rglob("*")
            if f.is_file() and f.suffix.lower() in SUB_EXT]


def unique_target(target: Path) -> Path:
    if not target.exists():
        return target
    i = 2
    while True:
        cand = target.with_name(f"{target.stem} ({i}){target.suffix}")
        if not cand.exists():
            return cand
        i += 1


def safe_move(src: Path, dst: Path) -> None:
    size = src.stat().st_size
    shutil.move(str(src), str(dst))
    if not dst.exists() or dst.stat().st_size != size:
        raise OSError(f"Prüfung fehlgeschlagen nach dem Verschieben: {dst}")


def _force_remove(func, path, _exc: BaseException) -> None:
    # Schreibgeschützte Dateien (Windows) entsperren und nochmals versuchen
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_folder(folder: Path) -> None:
    shutil.rmtree(folder, onexc=_force_remove)


# --------------------------------------------------------------------------
# Interaktion
# --------------------------------------------------------------------------

def choose_name(folder: Path, video: Path) -> str | None:
    """Gibt den gewählten Namen (ohne Endung) zurück, None = überspringen.
    Wirft KeyboardInterrupt bei 'q'."""
    options = suggestions(folder.name, video.stem)
    print(f"\n📁 {folder.name}")
    print(f"   🎬 {video.relative_to(folder)}  ({video.stat().st_size / 1e9:.2f} GB)")
    if options:
        for i, opt in enumerate(options, 1):
            print(f"   [{i}] {opt}{video.suffix}")
    else:
        print("   (kein Vorschlag möglich: Titel oder Jahr nicht gefunden)")
    print("   [e] eigenen Namen eingeben   [s] überspringen   [q] beenden")

    default = "1" if options else "e"
    while True:
        ans = input(f"   Auswahl [{default}]: ").strip().lower() or default
        if ans == "q":
            raise KeyboardInterrupt
        if ans == "s":
            return None
        if ans == "e":
            vorschlag = options[0] if options else ""
            custom = input(f"   Name ohne Endung [{vorschlag}]: ").strip() or vorschlag
            custom = sanitize(custom)
            if custom:
                return custom
            continue
        if ans.isdigit() and 1 <= int(ans) <= len(options):
            return options[int(ans) - 1]
        print("   Ungültige Eingabe.")


# --------------------------------------------------------------------------
# Hauptprogramm
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Filme aus Unterordnern holen und umbenennen.")
    ap.add_argument("ordner", nargs="?", help="Hauptordner mit den Film-Unterordnern")
    ap.add_argument("--dry-run", action="store_true",
                    help="Nur anzeigen, was passieren würde – nichts verändern")
    ap.add_argument("--keep-subs", action="store_true",
                    help="Untertitel (.srt usw.) mit gleichem Namen mitnehmen")
    args = ap.parse_args()

    root = Path(args.ordner or input("Pfad zum Filmordner: ").strip().strip('"')).expanduser()
    if not root.is_dir():
        print(f"Ordner nicht gefunden: {root}")
        return 1

    subfolders = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name.lower())
    print(f"{len(subfolders)} Unterordner in {root}"
          + ("   (DRY-RUN: es wird nichts verändert)" if args.dry_run else ""))

    done, skipped = [], []
    try:
        for folder in subfolders:
            video, reason = find_main_video(folder)
            if video is None:
                skipped.append((folder.name, reason))
                continue

            name = choose_name(folder, video)
            if name is None:
                skipped.append((folder.name, "von dir übersprungen"))
                continue

            target = unique_target(root / f"{name}{video.suffix.lower()}")
            subs = find_subtitles(folder) if args.keep_subs else []

            if args.dry_run:
                print(f"   → würde verschieben nach: {target.name}")
                for s in subs:
                    print(f"   → würde Untertitel mitnehmen: {s.name}")
                print(f"   → würde Ordner löschen: {folder.name}")
                done.append(target.name)
                continue

            try:
                safe_move(video, target)
                for i, s in enumerate(subs):
                    suffix = f".{i}" if len(subs) > 1 else ""
                    safe_move(s, unique_target(root / f"{target.stem}{suffix}{s.suffix.lower()}"))
                remove_folder(folder)
                print(f"   ✅ {target.name}")
                done.append(target.name)
            except Exception as exc:  # Ordner bleibt bei Fehlern bestehen
                print(f"   ❌ Fehler: {exc}  (Ordner wurde NICHT gelöscht)")
                skipped.append((folder.name, f"Fehler: {exc}"))
    except KeyboardInterrupt:
        print("\nAbgebrochen.")

    print(f"\n=== Fertig: {len(done)} verarbeitet, {len(skipped)} übersprungen ===")
    for name, reason in skipped:
        print(f"   – {name}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Kontaktangabe für Abrufe im Internet: liest die E-Mail-Adresse aus kontakt.ini (nur lokal, nie im Repository).

Manche Datenanbieter möchten einen Abruf einer Person zuordnen können. Die Adresse gehört aber nicht in den öffentlichen
Code. Vorlage: kontakt.ini.beispiel. Fehlt kontakt.ini oder ist sie leer, wird der Abruf ohne Kontaktangabe gemacht.
"""
import configparser
from pathlib import Path

KONTAKT_INI = Path(__file__).resolve().parent / 'kontakt.ini'


def user_agent(programm, ini=KONTAKT_INI):
    """Liefert die Programmkennung, z. B. 'weather-downloader/1.0', mit Kontaktangabe, falls eine hinterlegt ist."""
    config = configparser.ConfigParser(interpolation=None)
    config.read(ini, encoding='utf-8-sig')  # -sig: manche Windows-Editoren schreiben ein BOM an den Anfang
    email = config.get('kontakt', 'email', fallback='').strip()
    return f'{programm} (Contact: {email})' if email else programm

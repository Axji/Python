"""Einmalige Anmeldung bei Garmin Connect (in einem normalen Terminal ausführen, fragt E-Mail, Passwort und ggf. MFA-Code).

Speichert nur die Login-Tokens in garmin/.tokens/ (gültig ca. ein Jahr), nicht das Passwort.
garmin_download.py nutzt danach diese Tokens. Laufen sie ab, meldet der Job einen Fehler: dann dieses Skript erneut ausführen.

Aufruf:  garmin/.venv/bin/python garmin/garmin_login.py
"""
import getpass
import sys
from pathlib import Path

from garminconnect import Garmin

TOKEN_DIR = Path(__file__).resolve().parent / ".tokens"


def main() -> int:
    email = input("Garmin-E-Mail: ").strip()
    passwort = getpass.getpass("Garmin-Passwort: ")
    garmin = Garmin(email, passwort, prompt_mfa=lambda: input("MFA-Code (aus E-Mail/App): ").strip())
    garmin.login(str(TOKEN_DIR))  # meldet sich mit Passwort an und speichert die Tokens (nur für dich lesbar)
    garmin.client.dump(str(TOKEN_DIR))
    print(f"Angemeldet als {garmin.get_full_name()}. Tokens gespeichert in {TOKEN_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

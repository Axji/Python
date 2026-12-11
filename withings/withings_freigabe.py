"""Einmalige Freigabe für den Withings-Datenabruf: erzeugt token.json.

Ablauf:
  1. python3 withings/withings_freigabe.py
  2. Den angezeigten Link im Browser öffnen, mit dem Withings-Konto anmelden und den Zugriff erlauben.
  3. Der Browser springt auf http://localhost:8080/callback?code=... und zeigt eine Fehlerseite. Das ist normal.
  4. Die ganze Adresse aus der Adresszeile kopieren und hier einfügen, dann Enter.
     Der Code gilt nur etwa 30 Sekunden. Ist er abgelaufen, einfach nochmals von vorne beginnen.
"""
import secrets
import sys
from urllib.parse import parse_qs, urlencode, urlparse

from withings_download import AUTH_URL, SCOPE, TOKEN, WithingsFehler, lade_config, token_anfordern


def main() -> int:
    cfg = lade_config()
    redirect = cfg.get("redirect_uri", "http://localhost:8080/callback").strip()
    state = secrets.token_urlsafe(8)
    link = f"{AUTH_URL}?" + urlencode({"response_type": "code", "client_id": cfg["client_id"].strip(),
                                       "scope": SCOPE, "redirect_uri": redirect, "state": state})
    print("1. Diesen Link im Browser öffnen und den Zugriff erlauben:\n")
    print(link)
    print("\n2. Danach SOFORT die ganze Adresse aus der Adresszeile (beginnt mit " + redirect + ") hier einfügen:")
    eingabe = input("> ").strip()
    params = parse_qs(urlparse(eingabe).query) if "?" in eingabe else {"code": [eingabe]}
    if "code" not in params:
        print(f"Kein Code in der Adresse gefunden: {eingabe[:200]}")
        return 1
    if "state" in params and params["state"][0] != state:
        print("Die Adresse gehört zu einem anderen Link (state passt nicht). Bitte nochmals von vorne.")
        return 1
    try:
        body = token_anfordern(cfg, grant_type="authorization_code", code=params["code"][0], redirect_uri=redirect)
    except WithingsFehler as e:
        print(f"FEHLER: {e}\nMeist ist der Code abgelaufen (30 Sekunden). Bitte nochmals von vorne.")
        return 1
    print(f"OK: Zugriff erteilt für Benutzer {body.get('userid')}, Token gespeichert in {TOKEN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

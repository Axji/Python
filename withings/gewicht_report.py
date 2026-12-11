"""Baut aus den Withings-CSV-Dateien eine Gewichtsseite für den lokalen Webserver (nicht für axel.goggola.ch).

Ziel: /var/www/monitoring/gewicht.html (http://<server>/monitoring/gewicht.html, nur Heimnetz und Tailnet).
Umgebungsvariable GEWICHT_HTML überschreibt das Ziel. Die Seite ist eigenständig (Daten eingebettet, keine externen
Dateien) und wird von withings_download.py nach jedem Lauf neu gebaut.

Aufruf:
  python3 withings/gewicht_report.py
"""
import csv
import json
import os
import sys
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from statistics import mean

BASE_DIR = Path(__file__).resolve().parent
MESSUNGEN = BASE_DIR / "daten" / "messungen"
ZIEL = Path(os.environ.get("GEWICHT_HTML", "/var/www/monitoring/gewicht.html"))
TREND_TAGE = 15  # gleitender Mittelwert über ±15 Tage
LUECKE_TAGE = 60  # längere Messpausen unterbrechen die Trendlinie


def lade() -> list[dict]:
    zeilen = []
    for datei in sorted(MESSUNGEN.glob("*.csv")):
        with open(datei, newline="", encoding="utf-8") as f:
            for z in csv.DictReader(f):
                if z.get("gewicht_kg"):
                    fett = z.get("fettanteil_pct")
                    zeilen.append({"zeit": datetime.fromisoformat(z["zeit"]), "kg": float(z["gewicht_kg"]),
                                   "fett": float(fett) if fett else None})
    return sorted(zeilen, key=lambda z: z["zeit"])


def mit_trend(zeilen: list[dict], feld: str) -> list[float | None]:
    """Mittelwert aller Messungen im Fenster ±TREND_TAGE um jede Messung."""
    punkte = [(z["zeit"].timestamp(), z[feld]) for z in zeilen if z[feld] is not None]
    zeiten = [p[0] for p in punkte]
    fenster = TREND_TAGE * 86400
    trend = {}
    for t, _ in punkte:
        werte = [v for _, v in punkte[bisect_left(zeiten, t - fenster):bisect_right(zeiten, t + fenster)]]
        trend[t] = round(mean(werte), 2)
    return [trend.get(z["zeit"].timestamp()) if z[feld] is not None else None for z in zeilen]


def trend_vor(zeilen, trend, tage):
    """Trendwert der Messung, die am nächsten bei `tage` Tagen vor der letzten Messung liegt (max. 20 Tage daneben)."""
    ziel = zeilen[-1]["zeit"] - timedelta(days=tage)
    i = min(range(len(zeilen)), key=lambda k: abs(zeilen[k]["zeit"] - ziel))
    return trend[i] if abs(zeilen[i]["zeit"] - ziel) <= timedelta(days=20) else None


def kachel(titel, wert, zusatz) -> str:
    return (f'<div class="tile"><div class="t-label">{escape(titel)}</div><div class="t-value">{wert}</div>'
            f'<div class="t-sub">{zusatz}</div></div>')


def differenz(jetzt, frueher, tage_text) -> str:
    if frueher is None:
        return kachel(f"Veränderung {tage_text}", "–", "keine Messung zum Vergleich")
    d = jetzt - frueher
    pfeil = "▲" if d > 0.05 else "▼" if d < -0.05 else "■"
    return kachel(f"Veränderung {tage_text}", f"{pfeil} {d:+.1f} kg".replace(".", ","),
                  f"Trend {frueher:.1f} → {jetzt:.1f} kg".replace(".", ","))


def zahl(x, stellen=1) -> str:
    return f"{x:.{stellen}f}".replace(".", ",")


def baue(zeilen: list[dict]) -> str:
    trend_kg = mit_trend(zeilen, "kg")
    trend_fett = mit_trend(zeilen, "fett")
    letzte = zeilen[-1]
    tmin = min(zeilen, key=lambda z: z["kg"])
    tmax = max(zeilen, key=lambda z: z["kg"])
    kacheln = "".join([
        kachel("Letzte Messung", f"{zahl(letzte['kg'])} kg", f"{letzte['zeit']:%d.%m.%Y %H:%M}"),
        differenz(trend_kg[-1], trend_vor(zeilen, trend_kg, 30), "30 Tage"),
        differenz(trend_kg[-1], trend_vor(zeilen, trend_kg, 365), "1 Jahr"),
        kachel("Tiefst / Höchst", f"{zahl(tmin['kg'])} / {zahl(tmax['kg'])} kg",
               f"{tmin['zeit']:%m.%Y} / {tmax['zeit']:%m.%Y}"),
    ])

    jahre = {}
    for z in zeilen:
        jahre.setdefault(z["zeit"].year, []).append(z)
    tabelle = "".join(
        f"<tr><td>{j}</td><td>{len(zs)}</td><td>{zahl(mean(z['kg'] for z in zs))}</td>"
        f"<td>{zahl(min(z['kg'] for z in zs))}</td><td>{zahl(max(z['kg'] for z in zs))}</td>"
        f"<td>{zahl(mean(f)) if (f := [z['fett'] for z in zs if z['fett'] is not None]) else '–'}</td></tr>"
        for j, zs in sorted(jahre.items(), reverse=True))

    daten = [[int(z["zeit"].timestamp() * 1000), z["kg"], tk, z["fett"], tf]
             for z, tk, tf in zip(zeilen, trend_kg, trend_fett)]
    return (VORLAGE.replace("__KACHELN__", kacheln).replace("__TABELLE__", tabelle)
            .replace("__STAND__", f"{datetime.now():%d.%m.%Y %H:%M}").replace("__ANZAHL__", str(len(zeilen)))
            .replace("__ERSTE__", f"{zeilen[0]['zeit']:%d.%m.%Y}")
            .replace("__DATEN__", json.dumps(daten, separators=(",", ":")))
            .replace("__LUECKE__", str(LUECKE_TAGE)).replace("__TREND__", str(2 * TREND_TAGE)))


def schreibe(html: str) -> None:
    tmp = ZIEL.with_suffix(".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.chmod(0o644)
    tmp.replace(ZIEL)  # atomar: der Browser sieht nie eine halb geschriebene Seite


def erstellen() -> str:
    """Baut die Seite. Gibt '' zurück oder einen Fehlertext."""
    if not ZIEL.parent.is_dir():
        return f"Gewichtsseite: Ordner {ZIEL.parent} fehlt"
    zeilen = lade()
    if not zeilen:
        return "Gewichtsseite: keine Gewichtsmessungen gefunden"
    try:
        schreibe(baue(zeilen))
    except OSError as e:
        return f"Gewichtsseite: {e}"
    return ""


VORLAGE = r"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gewicht</title>
<style>
.viz-root{color-scheme:light;--bg:#f6f7f9;--surface-1:#ffffff;--text-primary:#191919;--text-secondary:#666666;
  --grid:#e6e6e6;--line:#e5e7eb;--series-1:#257de0;--series-2:#f47230}
@media (prefers-color-scheme:dark){.viz-root{color-scheme:dark;--bg:#0f141b;--surface-1:#191919;--text-primary:#efefef;
  --text-secondary:#9c9c9c;--grid:#2e2e2e;--line:#2a3544;--series-1:#338ced;--series-2:#e76624}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 system-ui,"Segoe UI",sans-serif}
.viz-root{background:var(--bg);color:var(--text-primary);min-height:100vh}
main{max-width:1000px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:20px;margin:0 0 4px} h2{font-size:16px;margin:0 0 2px}
a{color:inherit}
.sub{color:var(--text-secondary);font-size:13px;margin-bottom:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:16px}
.tile,.card{background:var(--surface-1);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.t-label{color:var(--text-secondary);font-size:13px} .t-value{font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}
.t-sub{color:var(--text-secondary);font-size:12px}
.filters{display:flex;gap:6px;margin:0 0 10px;flex-wrap:wrap}
.filters button{font:inherit;font-size:13px;padding:4px 12px;border-radius:99px;border:1px solid var(--line);
  background:var(--surface-1);color:var(--text-primary);cursor:pointer}
.filters button[aria-pressed=true]{background:var(--text-primary);color:var(--surface-1);border-color:var(--text-primary)}
.card{margin-bottom:12px;position:relative}
.head{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:4px 16px}
.legend{display:flex;gap:14px;font-size:12px;color:var(--text-secondary)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.k-dot{width:8px;height:8px;border-radius:50%;opacity:.45} .k-line{width:16px;height:2px;border-radius:1px}
.note{color:var(--text-secondary);font-size:12px}
svg{display:block;width:100%;touch-action:none}
svg text{fill:var(--text-secondary);font-size:11px;font-variant-numeric:tabular-nums}
.tip{position:absolute;pointer-events:none;background:var(--surface-1);border:1px solid var(--line);border-radius:8px;
  padding:6px 10px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.12);display:none;white-space:nowrap;z-index:2}
.tip b{display:block;margin-bottom:2px} .tip i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}
details{margin-top:16px} summary{cursor:pointer;font-weight:600}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:5px 10px;border-bottom:1px solid var(--line)} th:first-child,td:first-child{text-align:left}
th{color:var(--text-secondary);font-weight:600}
</style></head>
<body class="viz-root"><main>
<h1>Gewicht</h1>
<div class="sub">Withings-Waage · __ANZAHL__ Messungen seit __ERSTE__ · Stand __STAND__ · <a href="./">zum Dashboard</a></div>
<div class="tiles">__KACHELN__</div>

<div class="filters" role="group" aria-label="Zeitraum">
  <button data-j="1">1 Jahr</button><button data-j="3">3 Jahre</button><button data-j="5">5 Jahre</button>
  <button data-j="0">Alles</button>
</div>

<div class="card" id="c-kg">
  <div class="head"><h2>Gewicht (kg)</h2>
    <div class="legend"><span><i class="k-dot" style="background:var(--series-1)"></i>Messung</span>
    <span><i class="k-line" style="background:var(--series-1)"></i>Trend (Mittel über __TREND__ Tage)</span></div></div>
  <svg role="img" aria-label="Gewicht über die Zeit"></svg><div class="tip"></div>
</div>
<div class="card" id="c-fett">
  <div class="head"><h2>Fettanteil (%)</h2>
    <div class="legend"><span><i class="k-dot" style="background:var(--series-2)"></i>Messung</span>
    <span><i class="k-line" style="background:var(--series-2)"></i>Trend (Mittel über __TREND__ Tage)</span></div></div>
  <svg role="img" aria-label="Fettanteil über die Zeit"></svg><div class="tip"></div>
  <div class="note">Der Fettanteil ist eine Schätzung der Waage; zwischen verschiedenen Waagen-Modellen können die Werte springen.</div>
</div>

<details><summary>Tabelle pro Jahr</summary>
<table><thead><tr><th>Jahr</th><th>Messungen</th><th>Ø kg</th><th>Min kg</th><th>Max kg</th><th>Ø Fett %</th></tr></thead>
<tbody>__TABELLE__</tbody></table></details>
</main>
<script>
const D = __DATEN__;  // [zeit_ms, kg, trend_kg, fett_pct, trend_fett]
const LUECKE = __LUECKE__ * 864e5;
const fmt = (v, s = 1) => v == null ? "–" : v.toFixed(s).replace(".", ",");
const datum = t => new Date(t).toLocaleDateString("de-CH", {day: "2-digit", month: "2-digit", year: "numeric"});
const NS = "http://www.w3.org/2000/svg";
const el = (n, a, p) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); p && p.appendChild(e); return e; };

function niceTicks(lo, hi, n) {
  const roh = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(roh)));
  const s = [1, 2, 2.5, 5, 10].map(m => m * p).find(m => m >= roh);
  const out = []; for (let v = Math.ceil(lo / s) * s; v <= hi + 1e-9; v += s) out.push(+v.toFixed(6)); return out;
}

function chart(id, wert, trend, farbe, einheit, von) {
  const card = document.getElementById(id), svg = card.querySelector("svg"), tip = card.querySelector(".tip");
  svg.innerHTML = "";
  const pts = D.filter(d => d[0] >= von && d[wert] != null);
  if (!pts.length) return;
  const W = svg.clientWidth || 900, H = 300, m = {l: 44, r: 16, t: 10, b: 26};
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("height", H);
  const x0 = pts[0][0], x1 = Math.max(pts[pts.length - 1][0], x0 + 864e5);
  let lo = Math.min(...pts.map(d => d[wert])), hi = Math.max(...pts.map(d => d[wert]));
  const pad = Math.max((hi - lo) * .08, .5); lo -= pad; hi += pad;
  const yt = niceTicks(lo, hi, 5); lo = Math.min(lo, yt[0]); hi = Math.max(hi, yt[yt.length - 1]);
  const X = t => m.l + (t - x0) / (x1 - x0) * (W - m.l - m.r), Y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
  for (const v of yt) {
    el("line", {x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: "var(--grid)", "stroke-width": 1}, svg);
    el("text", {x: m.l - 6, y: Y(v) + 4, "text-anchor": "end"}, svg).textContent = fmt(v, Number.isInteger(v) ? 0 : 1);
  }
  // X-Achse: Jahre, bei kurzen Zeiträumen Monate
  const spanJ = (x1 - x0) / 3156e7, a = new Date(x0), ticks = [];
  if (spanJ > 2) { const step = spanJ > 8 ? 2 : 1; for (let j = a.getFullYear() + 1; j <= new Date(x1).getFullYear(); j += step) ticks.push([new Date(j, 0, 1).getTime(), String(j)]); }
  else { const step = spanJ > 1 ? 3 : 2; for (let d = new Date(a.getFullYear(), a.getMonth() + 1, 1); d.getTime() <= x1; d = new Date(d.getFullYear(), d.getMonth() + step, 1))
      ticks.push([d.getTime(), d.toLocaleDateString("de-CH", {month: "short", year: "2-digit"})]); }
  for (const [t, s] of ticks) el("text", {x: X(t), y: H - 6, "text-anchor": "middle"}, svg).textContent = s;
  // Messpunkte, Trendlinie (unterbrochen bei langen Messpausen)
  const g = el("g", {fill: farbe, "fill-opacity": .35}, svg);
  for (const d of pts) el("circle", {cx: X(d[0]).toFixed(1), cy: Y(d[wert]).toFixed(1), r: 2.5}, g);
  let pfad = "", prev = null;
  for (const d of pts) { if (d[trend] == null) continue;
    pfad += (prev == null || d[0] - prev > LUECKE ? "M" : "L") + X(d[0]).toFixed(1) + "," + Y(d[trend]).toFixed(1); prev = d[0]; }
  el("path", {d: pfad, fill: "none", stroke: farbe, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round"}, svg);
  // Endwert direkt beschriften
  const last = pts[pts.length - 1];
  el("circle", {cx: X(last[0]), cy: Y(last[trend] ?? last[wert]), r: 4, fill: farbe, stroke: "var(--surface-1)", "stroke-width": 2}, svg);
  // Fadenkreuz und Tooltip
  const cross = el("line", {y1: m.t, y2: H - m.b, stroke: "var(--text-secondary)", "stroke-width": 1, visibility: "hidden"}, svg);
  const mark = el("circle", {r: 5, fill: farbe, stroke: "var(--surface-1)", "stroke-width": 2, visibility: "hidden"}, svg);
  const zeigen = ev => {
    const r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) * W / r.width;
    const t = x0 + (px - m.l) / (W - m.l - m.r) * (x1 - x0);
    let lo2 = 0, hi2 = pts.length - 1; while (hi2 - lo2 > 1) { const mid = (lo2 + hi2) >> 1; pts[mid][0] < t ? lo2 = mid : hi2 = mid; }
    const d = Math.abs(pts[lo2][0] - t) < Math.abs(pts[hi2][0] - t) ? pts[lo2] : pts[hi2];
    cross.setAttribute("x1", X(d[0])); cross.setAttribute("x2", X(d[0])); cross.setAttribute("visibility", "visible");
    mark.setAttribute("cx", X(d[0])); mark.setAttribute("cy", Y(d[wert])); mark.setAttribute("visibility", "visible");
    tip.replaceChildren();
    const b = document.createElement("b"); b.textContent = datum(d[0]); tip.appendChild(b);
    const zeile = (txt, f) => { const z = document.createElement("div"); if (f) { const i = document.createElement("i"); i.style.background = f; z.appendChild(i); }
      z.appendChild(document.createTextNode(txt)); tip.appendChild(z); };
    zeile(`Messung ${fmt(d[wert])} ${einheit}`, farbe); zeile(`Trend ${fmt(d[trend])} ${einheit}`);
    if (wert === 1 && d[3] != null) zeile(`Fettanteil ${fmt(d[3])} %`);
    if (wert === 3) zeile(`Gewicht ${fmt(d[1])} kg`);
    tip.style.display = "block";
    const cr = card.getBoundingClientRect(), sx = X(d[0]) * r.width / W + r.left - cr.left;
    tip.style.left = Math.min(Math.max(sx + 12, 4), cr.width - tip.offsetWidth - 4) + "px";
    tip.style.top = (r.top - cr.top + 8) + "px";
  };
  svg.onpointermove = zeigen; svg.onpointerdown = zeigen;
  svg.onpointerleave = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); mark.setAttribute("visibility", "hidden"); };
}

let jahre = +(localStorage.getItem("gewicht-jahre") ?? 0);
function zeichne() {
  const ende = D[D.length - 1][0], von = jahre ? ende - jahre * 3156e7 : 0;
  document.querySelectorAll(".filters button").forEach(b => b.setAttribute("aria-pressed", +b.dataset.j === jahre));
  chart("c-kg", 1, 2, "var(--series-1)", "kg", von);
  chart("c-fett", 3, 4, "var(--series-2)", "%", von);
}
document.querySelectorAll(".filters button").forEach(b => b.onclick = () => { jahre = +b.dataset.j; localStorage.setItem("gewicht-jahre", jahre); zeichne(); });
let rz; addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(zeichne, 150); });
zeichne();
</script>
</body></html>
"""

if __name__ == "__main__":
    fehler = erstellen()
    print(fehler or f"Gewichtsseite geschrieben: {ZIEL}")
    sys.exit(1 if fehler else 0)

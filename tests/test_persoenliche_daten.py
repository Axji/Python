import os

from persoenliche_daten import ablage


def test_zusammenfuehren_ersetzt_und_sortiert(tmp_path):
    p = tmp_path / "2026-12.csv"
    assert ablage.zusammenfuehren(p, [{"zeit": "2026-12-02", "a": 2}, {"zeit": "2026-12-01", "a": 1}], "zeit") == 2
    assert ablage.zusammenfuehren(p, [{"zeit": "2026-12-01", "a": 1}], "zeit") == 0  # unverändert
    assert ablage.zusammenfuehren(p, [{"zeit": "2026-12-02", "a": 3, "b": None}], "zeit") == 1
    assert p.read_text(encoding="utf-8").splitlines() == ["zeit,a,b", "2026-12-01,1,", "2026-12-02,3,"]


def test_nas_abgleich_kopiert_nur_geaenderte(tmp_path, monkeypatch):
    lokal, nas = tmp_path / "lokal", tmp_path / "nas"
    nas.mkdir()
    monkeypatch.setattr(ablage, "NAS_DATEN", nas)
    (lokal / "a").mkdir(parents=True)
    (lokal / "a" / "x.csv").write_text("1")
    assert ablage.nas_abgleich(lokal, "quelle") == (1, "")
    assert ablage.nas_abgleich(lokal, "quelle") == (0, "")
    (lokal / "a" / "x.csv").write_text("2")  # gleiche Grösse, anderer Inhalt
    assert ablage.nas_abgleich(lokal, "quelle") == (1, "")
    assert (nas / "quelle" / "a" / "x.csv").read_text() == "2"
    (lokal / "a" / "x.csv").write_text("12")
    assert ablage.nas_abgleich(lokal, "quelle") == (1, "")
    assert (nas / "quelle" / "a" / "x.csv").read_text() == "12"


def test_nas_nicht_erreichbar(tmp_path, monkeypatch):
    monkeypatch.setattr(ablage, "NAS_DATEN", tmp_path / "fehlt")
    kopiert, fehler = ablage.nas_abgleich(tmp_path, "q")
    assert kopiert == 0 and "nicht erreichbar" in fehler

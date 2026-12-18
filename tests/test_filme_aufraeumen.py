import pytest

from filme_aufraeumen import find_main_video, parse_name, suggestions


@pytest.mark.parametrize(
    ("raw", "title", "year", "quality"),
    [
        ("The.Matrix.1999.1080p.BluRay.x264-GRP", "The Matrix", "1999", "1080p"),
        ("Inception (2010) [2160p] [YTS.MX]", "Inception", "2010", "2160p"),
        ("2001.A.Space.Odyssey.1968", "2001 A Space Odyssey", "1968", None),
        ("1917.2019.720p.WEB", "1917", "2019", "720p"),
        ("Blade Runner 2049", "Blade Runner 2049", None, None),
        ("der.pate.1972.4K", "Der Pate", "1972", "2160p"),
    ],
)
def test_parse_name(raw, title, year, quality):
    p = parse_name(raw)
    assert (p.title, p.year, p.quality) == (title, year, quality)


def test_suggestions_fill_gaps_from_file():
    assert suggestions("Blade Runner 2049", "Blade.Runner.2049.2017.1080p")[0] == "Blade Runner 2049 (2017) 1080p"


def test_sample_is_ignored(tmp_path):
    (tmp_path / "Sample").mkdir()
    (tmp_path / "film.mkv").write_bytes(b"\0" * 200)
    (tmp_path / "Sample" / "film.mkv").write_bytes(b"\0" * 100)
    (tmp_path / "film-sample.mkv").write_bytes(b"\0" * 100)
    video, _ = find_main_video(tmp_path, min_size=0)
    assert video == tmp_path / "film.mkv"


def test_two_big_videos_are_skipped(tmp_path):
    (tmp_path / "teil1.mkv").write_bytes(b"\0" * 200)
    (tmp_path / "teil2.mkv").write_bytes(b"\0" * 180)
    video, reason = find_main_video(tmp_path, min_size=0)
    assert video is None
    assert "2 grosse Videos" in reason

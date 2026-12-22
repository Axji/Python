"""Tests für kontakt.py: Programmkennung mit und ohne hinterlegte Kontaktadresse."""
import pytest

from kontakt import user_agent


def test_without_file(tmp_path):
    assert user_agent('test/1.0', tmp_path / 'fehlt.ini') == 'test/1.0'


@pytest.mark.parametrize('text', ['', '[kontakt]\n', '[kontakt]\nemail =\n'])
def test_without_address(tmp_path, text):
    ini = tmp_path / 'kontakt.ini'
    ini.write_text(text, encoding='utf-8')
    assert user_agent('test/1.0', ini) == 'test/1.0'


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig'])
def test_with_address(tmp_path, encoding):
    ini = tmp_path / 'kontakt.ini'
    ini.write_text('[kontakt]\nemail = test@example.com\n', encoding=encoding)
    assert user_agent('test/1.0', ini) == 'test/1.0 (Contact: test@example.com)'

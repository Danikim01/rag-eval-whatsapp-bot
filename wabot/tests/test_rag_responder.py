import logging

from business.catalogo.fotos import ENV_URL, FotosSheet
from wabot.rag_responder import cargar_fotos


def test_cargar_fotos_warns_when_url_missing(monkeypatch, caplog):
    monkeypatch.delenv(ENV_URL, raising=False)
    with caplog.at_level(logging.WARNING):
        assert cargar_fotos() is None
    assert any(ENV_URL in r.getMessage() for r in caplog.records)


def test_cargar_fotos_returns_sheet_without_warning(monkeypatch, caplog):
    monkeypatch.setenv(ENV_URL, "https://example.com/fotos.csv")
    with caplog.at_level(logging.WARNING):
        assert isinstance(cargar_fotos(), FotosSheet)
    assert not caplog.records

import pytest

from wabot.timing import env_seconds


def test_returns_default_when_unset(monkeypatch):
    monkeypatch.delenv("X_SECONDS", raising=False)
    assert env_seconds("X_SECONDS", 7200.0) == 7200.0


def test_reads_override(monkeypatch):
    monkeypatch.setenv("X_SECONDS", "120")
    assert env_seconds("X_SECONDS", 7200.0) == 120.0


@pytest.mark.parametrize("raw", ["", "abc", "0", "-5"])
def test_invalid_falls_back_to_default(monkeypatch, raw):
    monkeypatch.setenv("X_SECONDS", raw)
    assert env_seconds("X_SECONDS", 7200.0) == 7200.0

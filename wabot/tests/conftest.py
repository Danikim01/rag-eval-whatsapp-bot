import pytest

TEST_HMAC_KEY = "test-hmac-key"


@pytest.fixture(autouse=True)
def hmac_key_env(monkeypatch):
    monkeypatch.setenv("WABOT_HMAC_KEY", TEST_HMAC_KEY)

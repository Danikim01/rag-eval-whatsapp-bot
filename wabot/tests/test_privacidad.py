import hashlib
import hmac

from wabot.privacidad import hmac_cliente


def test_matches_hmac_sha256_hex():
    expected = hmac.new(b"clave", b"5491111111111", hashlib.sha256).hexdigest()
    assert hmac_cliente("clave", "5491111111111") == expected


def test_is_deterministic_and_not_the_raw_number():
    first = hmac_cliente("clave", "5491111111111")
    assert first == hmac_cliente("clave", "5491111111111")
    assert "5491111111111" not in first


def test_depends_on_key_and_client():
    base = hmac_cliente("clave", "5491111111111")
    assert base != hmac_cliente("otra", "5491111111111")
    assert base != hmac_cliente("clave", "5491122222222")

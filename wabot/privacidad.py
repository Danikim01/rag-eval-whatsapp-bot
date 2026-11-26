import hashlib
import hmac


def hmac_cliente(clave: str, wa_id: str) -> str:
    return hmac.new(clave.encode(), wa_id.encode(), hashlib.sha256).hexdigest()

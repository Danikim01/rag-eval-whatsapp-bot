import json
import urllib.request
from collections.abc import Callable
from typing import Protocol

from pydantic import ValidationError

from business.catalogo.fuente import FuenteNoDisponible, ItemStock, ResultadoStock

WRITE_TIMEOUT_SECONDS = 10
ENV_WEBHOOK_URL = "STOCK_WEBHOOK_URL"
ENV_WEBHOOK_TOKEN = "STOCK_WEBHOOK_TOKEN"


class EscritorStock(Protocol):
    def descontar(self, items: list[ItemStock]) -> ResultadoStock: ...


def _post_http(url: str, cuerpo: bytes) -> str:
    request = urllib.request.Request(url, data=cuerpo, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=WRITE_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8")


class WebhookEscritor:
    def __init__(self, url: str, token: str, post: Callable[[str, bytes], str] | None = None) -> None:
        self._url = url
        self._token = token
        self._post = post or _post_http

    def descontar(self, items: list[ItemStock]) -> ResultadoStock:
        cuerpo = json.dumps(
            {"token": self._token, "items": [i.model_dump() for i in items]}
        ).encode("utf-8")
        try:
            data = json.loads(self._post(self._url, cuerpo))
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError("respuesta no ok")
            return ResultadoStock(
                aplicados=[ItemStock(**i) for i in data.get("aplicados", [])],
                faltantes=[ItemStock(**i) for i in data.get("faltantes", [])],
            )
        except (OSError, ValueError, TypeError, ValidationError) as exc:
            raise FuenteNoDisponible("No se pudo actualizar el stock") from exc

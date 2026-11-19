import csv
import io
import os
import time
import unicodedata
import urllib.request
from collections.abc import Callable

from pydantic import ValidationError

from modamayor.catalogo.fuente import FuenteNoDisponible, Variante

CACHE_TTL_SECONDS = 60.0
FETCH_TIMEOUT_SECONDS = 5
ENV_URL = "CATALOGO_CSV_URL"


def normalizar(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    return " ".join(sin_tildes.lower().split())


def _fetch_http(url: str) -> str:
    with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8")


def _parse_fila(fila: dict[str, str | None]) -> Variante | None:
    foto = (fila.get("foto_url") or "").strip()
    try:
        return Variante(
            modelo=(fila.get("modelo") or "").strip(),
            color=(fila.get("color") or "").strip(),
            talle=(fila.get("talle") or "").strip(),
            unidades=int((fila.get("unidades") or "").strip()),
            precio=int((fila.get("precio") or "").strip()),
            categoria=(fila.get("categoria") or "").strip(),
            descripcion=(fila.get("descripcion") or "").strip(),
            foto_url=foto if foto.startswith("https://") else None,
        )
    except (ValueError, ValidationError):
        return None


def parse_csv(texto: str) -> list[Variante]:
    variantes: list[Variante] = []
    for fila in csv.DictReader(io.StringIO(texto)):
        variante = _parse_fila(fila)
        if variante is not None and variante.modelo:
            variantes.append(variante)
    return variantes


class SheetCatalogo:
    def __init__(
        self,
        url: str,
        ttl: float = CACHE_TTL_SECONDS,
        fetch: Callable[[str], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._ttl = ttl
        self._fetch = fetch or _fetch_http
        self._clock = clock
        self._cache: list[Variante] | None = None
        self._cached_at: float = 0.0

    @classmethod
    def from_env(cls) -> "SheetCatalogo":
        url = os.environ.get(ENV_URL)
        if not url:
            raise RuntimeError(f"Falta la variable de entorno {ENV_URL} con la URL del CSV publicado")
        return cls(url)

    def _variantes(self) -> list[Variante]:
        now = self._clock()
        if self._cache is not None and now - self._cached_at < self._ttl:
            return self._cache
        try:
            self._cache = parse_csv(self._fetch(self._url))
            self._cached_at = now
        except Exception as exc:
            if self._cache is None:
                raise FuenteNoDisponible("No se pudo leer el catalogo") from exc
        return self._cache

    def buscar_variantes(
        self, modelo: str, color: str | None = None, talle: str | None = None
    ) -> list[Variante]:
        todas = self._variantes()
        consulta = normalizar(modelo)
        exactas = [v for v in todas if normalizar(v.modelo) == consulta]
        if exactas:
            candidatas = exactas
        else:
            tokens = consulta.split()
            candidatas = [
                v for v in todas if tokens and all(t in normalizar(v.modelo) for t in tokens)
            ]
        if color is not None:
            candidatas = [v for v in candidatas if normalizar(v.color) == normalizar(color)]
        if talle is not None:
            candidatas = [v for v in candidatas if normalizar(v.talle) == normalizar(talle)]
        return candidatas

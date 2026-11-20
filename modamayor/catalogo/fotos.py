import csv
import io
import logging
import os
import time
from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from modamayor.catalogo.sheet import CACHE_TTL_SECONDS, _fetch_http, raiz_color

ENV_URL = "FOTOS_CSV_URL"

log = logging.getLogger("modamayor")


COLUMNAS = ("foto_id", "modelo_id", "color", "orden", "archivo", "url")


class DatosInvalidos(ValueError):
    pass


class Foto(BaseModel):
    model_config = ConfigDict(frozen=True)

    foto_id: str = Field(min_length=1)
    modelo_id: str = Field(min_length=1)
    color: str = Field(min_length=1)
    orden: Annotated[int, Field(ge=0)]
    archivo: str = Field(min_length=1)
    url: str

    @field_validator("url")
    @classmethod
    def _solo_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("url debe ser https")
        return value


def _entero(valor: str) -> int:
    try:
        return int(valor.strip())
    except ValueError:
        raise ValueError("orden debe ser un entero") from None


def parse_fotos_csv(texto: str) -> list[Foto]:
    lector = csv.DictReader(io.StringIO(texto))
    faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
    if faltan:
        raise DatosInvalidos(f"faltan columnas: {', '.join(faltan)}")
    fotos: list[Foto] = []
    vistos: set[str] = set()
    for numero, fila in enumerate(lector, start=2):
        try:
            foto = (
                Foto(
                    foto_id=(fila.get("foto_id") or "").strip(),
                    modelo_id=(fila.get("modelo_id") or "").strip(),
                    color=(fila.get("color") or "").strip(),
                    orden=_entero(fila.get("orden") or ""),
                    archivo=(fila.get("archivo") or "").strip(),
                    url=(fila.get("url") or "").strip(),
                )
            )
            if foto.foto_id in vistos:
                raise ValueError(f"foto_id duplicado: {foto.foto_id}")
            vistos.add(foto.foto_id)
            fotos.append(foto)
        except (ValueError, ValidationError) as exc:
            raise DatosInvalidos(f"fila {numero}: {_motivo(exc)}") from exc
    return fotos


def _motivo(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors())
    return str(exc)


class FotosSheet:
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
        self._cache: list[Foto] | None = None
        self._cached_at: float = 0.0

    @classmethod
    def from_env(cls) -> "FotosSheet | None":
        url = os.environ.get(ENV_URL)
        return cls(url) if url else None

    def _fotos(self) -> list[Foto]:
        now = self._clock()
        if self._cache is not None and now - self._cached_at < self._ttl:
            return self._cache
        try:
            self._cache = parse_fotos_csv(self._fetch(self._url))
        except Exception:
            log.warning("hoja de fotos no disponible", exc_info=True)
            if self._cache is None:
                return []
        self._cached_at = now
        return self._cache

    def fotos_de(self, modelo_id: str, color: str) -> tuple[list[str], bool]:
        propias = sorted(
            (
                f
                for f in self._fotos()
                if f.modelo_id == modelo_id and raiz_color(f.color) == raiz_color(color)
            ),
            key=lambda f: f.orden,
        )
        return [f.url for f in propias], False

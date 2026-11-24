import csv
import io
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from business.catalogo.sheet import CACHE_TTL_SECONDS, _fetch_http, normalizar

ENV_MEDIDAS = "MEDIDAS_CSV_URL"
ENV_DETALLE = "DETALLE_CSV_URL"

log = logging.getLogger("business")

COLUMNAS_MEDIDAS = ("modelo_id", "talle", "medida", "cm")
COLUMNAS_DETALLE = ("modelo_id", "tela", "detalles")


class DatosInvalidos(ValueError):
    pass


class Medida(BaseModel):
    model_config = ConfigDict(frozen=True)

    modelo_id: str = Field(min_length=1)
    talle: str = Field(min_length=1)
    medida: str = Field(min_length=1)
    cm: float = Field(gt=0)


class Detalle(BaseModel):
    model_config = ConfigDict(frozen=True)

    modelo_id: str = Field(min_length=1)
    tela: str = ""
    detalles: str = ""


@dataclass(frozen=True)
class Ficha:
    medidas: dict[str, float] = field(default_factory=dict)
    tela: str = ""
    detalles: str = ""


def _motivo(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors())
    return str(exc)


def _celda(fila: dict[str, str | None], clave: str) -> str:
    return (fila.get(clave) or "").strip()


def _leer(texto: str, columnas: tuple[str, ...]) -> csv.DictReader:
    lector = csv.DictReader(io.StringIO(texto))
    faltan = [c for c in columnas if c not in (lector.fieldnames or [])]
    if faltan:
        raise DatosInvalidos(f"faltan columnas: {', '.join(faltan)}")
    return lector


def parse_medidas_csv(texto: str) -> list[Medida]:
    filas: list[Medida] = []
    for numero, fila in enumerate(_leer(texto, COLUMNAS_MEDIDAS), start=2):
        try:
            filas.append(
                Medida(
                    modelo_id=_celda(fila, "modelo_id"),
                    talle=_celda(fila, "talle"),
                    medida=_celda(fila, "medida"),
                    cm=_celda(fila, "cm").replace(",", "."),
                )
            )
        except ValidationError as exc:
            raise DatosInvalidos(f"fila {numero}: {_motivo(exc)}") from exc
    return filas


def parse_detalle_csv(texto: str) -> list[Detalle]:
    filas: list[Detalle] = []
    for numero, fila in enumerate(_leer(texto, COLUMNAS_DETALLE), start=2):
        try:
            filas.append(
                Detalle(
                    modelo_id=_celda(fila, "modelo_id"),
                    tela=_celda(fila, "tela"),
                    detalles=_celda(fila, "detalles"),
                )
            )
        except ValidationError as exc:
            raise DatosInvalidos(f"fila {numero}: {_motivo(exc)}") from exc
    return filas


def clave_talle(talle: str) -> str:
    base = normalizar(talle)
    return re.sub(r"^t(?=\d+$)", "", base)


class MedidasSheet:
    def __init__(
        self,
        url_medidas: str,
        url_detalle: str,
        ttl: float = CACHE_TTL_SECONDS,
        fetch: Callable[[str], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url_medidas = url_medidas
        self._url_detalle = url_detalle
        self._ttl = ttl
        self._fetch = fetch or _fetch_http
        self._clock = clock
        self._cache: tuple[list[Medida], list[Detalle]] | None = None
        self._cached_at: float = 0.0

    @classmethod
    def from_env(cls) -> "MedidasSheet | None":
        medidas = os.environ.get(ENV_MEDIDAS)
        detalle = os.environ.get(ENV_DETALLE)
        return cls(medidas, detalle) if medidas and detalle else None

    def _datos(self) -> tuple[list[Medida], list[Detalle]]:
        now = self._clock()
        if self._cache is not None and now - self._cached_at < self._ttl:
            return self._cache
        try:
            self._cache = (
                parse_medidas_csv(self._fetch(self._url_medidas)),
                parse_detalle_csv(self._fetch(self._url_detalle)),
            )
        except Exception:
            log.warning("hojas de medidas no disponibles", exc_info=True)
            if self._cache is None:
                return [], []
        self._cached_at = now
        return self._cache

    def talles_de(self, modelo_id: str) -> list[str]:
        vistos: dict[str, str] = {}
        for m in self._datos()[0]:
            if m.modelo_id == modelo_id:
                vistos.setdefault(clave_talle(m.talle), m.talle)
        return list(vistos.values())

    def ficha(self, modelo_id: str, talle: str) -> Ficha | None:
        medidas_all, detalles_all = self._datos()
        clave = clave_talle(talle)
        propias = [m for m in medidas_all if m.modelo_id == modelo_id]
        detalle = next((d for d in detalles_all if d.modelo_id == modelo_id), None)
        if not propias and detalle is None:
            return None
        medidas = {m.medida: m.cm for m in propias if clave_talle(m.talle) == clave}
        return Ficha(
            medidas=medidas,
            tela=detalle.tela if detalle else "",
            detalles=detalle.detalles if detalle else "",
        )

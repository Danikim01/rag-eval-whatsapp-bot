import re
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator


SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class FuenteNoDisponible(Exception):
    pass


class Variante(BaseModel):
    model_config = ConfigDict(frozen=True)

    modelo_id: str = ""
    modelo: str
    color: str
    talle: str
    unidades: Annotated[int, Field(ge=0)]
    precio: Annotated[int, Field(ge=0)]
    categoria: str
    subcategoria: str = ""
    descripcion: str
    foto_url: str | None = None

    @field_validator("modelo_id", "subcategoria")
    @classmethod
    def _slug(cls, value: str) -> str:
        if value and not SLUG.match(value):
            raise ValueError("debe ser un slug en minusculas con guiones")
        return value

    @field_validator("foto_url")
    @classmethod
    def _solo_https(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("foto_url debe ser https")
        return value


class FuenteCatalogo(Protocol):
    def buscar_variantes(
        self, modelo: str, color: str | None = None, talle: str | None = None
    ) -> list[Variante]: ...

    def listar_variantes(self, categoria: str | None = None) -> list[Variante]: ...

from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FuenteNoDisponible(Exception):
    pass


class Variante(BaseModel):
    model_config = ConfigDict(frozen=True)

    modelo: str
    color: str
    talle: str
    unidades: Annotated[int, Field(ge=0)]
    precio: Annotated[int, Field(ge=0)]
    categoria: str
    descripcion: str
    foto_url: str | None = None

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

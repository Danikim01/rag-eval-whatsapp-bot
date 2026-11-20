from dataclasses import dataclass


@dataclass(frozen=True)
class Imagen:
    url: str
    caption: str = ""


@dataclass(frozen=True)
class Respuesta:
    texto: str
    medios: tuple[Imagen, ...] = ()

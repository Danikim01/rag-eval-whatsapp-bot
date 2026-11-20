from modamayor.respuesta import Imagen

MAX_IMAGENES = 3


class MediaCollector:
    def __init__(self, max_items: int = MAX_IMAGENES) -> None:
        self._max = max_items
        self._imagenes: list[Imagen] = []
        self._vistas: set[str] = set()
        self._descartadas = 0

    def agregar(self, imagen: Imagen) -> bool:
        if imagen.url in self._vistas:
            return False
        self._vistas.add(imagen.url)
        if len(self._imagenes) >= self._max:
            self._descartadas += 1
            return False
        self._imagenes.append(imagen)
        return True

    def imagenes(self) -> tuple[Imagen, ...]:
        return tuple(self._imagenes)

    @property
    def descartadas(self) -> int:
        return self._descartadas

    @property
    def total(self) -> int:
        return len(self._imagenes) + self._descartadas

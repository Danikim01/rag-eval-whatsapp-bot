import os
import time
from collections.abc import Callable

from business.catalogo.sheet import normalizar, raiz_color

TTL_SEGUNDOS = 600.0
MAX_FOTOS = 6

Clave = tuple[str, str, str]


class FotosEnviadas:
    def __init__(
        self,
        ttl: float = TTL_SEGUNDOS,
        max_fotos: int = MAX_FOTOS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl
        self._max_fotos = max_fotos
        self._envios: dict[str, list[float]] = {}
        self._clock = clock
        self._enviadas: dict[Clave, dict[str, float]] = {}
        self._nombres: dict[tuple[str, str], str] = {}

    @classmethod
    def desde_env(cls, clock: Callable[[], float] = time.monotonic) -> "FotosEnviadas":
        try:
            maximo = int(os.environ.get("FOTOS_MAX", ""))
        except ValueError:
            maximo = MAX_FOTOS
        return cls(max_fotos=maximo if maximo > 0 else MAX_FOTOS, clock=clock)

    @property
    def limite(self) -> int:
        return self._max_fotos

    @property
    def ttl_minutos(self) -> int:
        return int(self._ttl // 60)

    @staticmethod
    def _clave(conversacion: str, modelo: str, color: str | None) -> Clave:
        return (conversacion, normalizar(modelo), raiz_color(color) if color else "")

    def _purgar(self) -> None:
        ahora = self._clock()
        for clave in list(self._enviadas):
            vigentes = {u: t for u, t in self._enviadas[clave].items() if ahora - t < self._ttl}
            if vigentes:
                self._enviadas[clave] = vigentes
            else:
                del self._enviadas[clave]
        for conversacion in list(self._envios):
            vigentes = [t for t in self._envios[conversacion] if ahora - t < self._ttl]
            if vigentes:
                self._envios[conversacion] = vigentes
            else:
                del self._envios[conversacion]
        activas = {(c, m) for c, m, _ in self._enviadas}
        for clave_nombre in list(self._nombres):
            if clave_nombre not in activas:
                del self._nombres[clave_nombre]

    def pendientes(
        self, conversacion: str, modelo: str, color: str | None, urls: list[str]
    ) -> list[str]:
        self._purgar()
        previas = self._enviadas.get(self._clave(conversacion, modelo, color), {})
        return [u for u in urls if u not in previas]

    def registrar(
        self, conversacion: str, modelo: str, color: str | None, urls: list[str]
    ) -> None:
        ahora = self._clock()
        self._nombres[(conversacion, normalizar(modelo))] = modelo
        registro = self._enviadas.setdefault(self._clave(conversacion, modelo, color), {})
        envios = self._envios.setdefault(conversacion, [])
        for url in urls:
            registro[url] = ahora
            envios.append(ahora)

    def modelos(self, conversacion: str) -> list[str]:
        self._purgar()
        nombres: list[str] = []
        for (conv, modelo, _), _urls in self._enviadas.items():
            if conv != conversacion:
                continue
            nombre = self._nombres.get((conv, modelo), modelo)
            if nombre not in nombres:
                nombres.append(nombre)
        return nombres

    def cupo(self, conversacion: str) -> int:
        ahora = self._clock()
        vigentes = [t for t in self._envios.get(conversacion, []) if ahora - t < self._ttl]
        if vigentes:
            self._envios[conversacion] = vigentes
        else:
            self._envios.pop(conversacion, None)
        return max(0, self._max_fotos - len(vigentes))

    def tamano(self) -> int:
        self._purgar()
        return sum(len(r) for r in self._enviadas.values())

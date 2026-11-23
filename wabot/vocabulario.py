import os
import re
from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher

from business.catalogo.sheet import normalizar

PALABRA = re.compile(r"[^\W\d_]+")
LARGO_MINIMO = 6
UMBRAL = 0.75


class Vocabulario:
    def __init__(self, palabras: Mapping[str, str]) -> None:
        self._palabras = dict(palabras)

    @classmethod
    def desde_terminos(cls, terminos: Iterable[str]) -> "Vocabulario":
        palabras: dict[str, str] = {}
        for termino in terminos:
            for palabra in PALABRA.findall(termino):
                palabras.setdefault(normalizar(palabra), palabra.lower())
        return cls(palabras)

    def prompt(self) -> str:
        return " ".join(sorted(set(self._palabras.values())))

    def _mejor(self, palabra: str) -> str | None:
        clave = normalizar(palabra)
        if len(clave) < LARGO_MINIMO or clave in self._palabras:
            return None
        mejor, puntaje = None, UMBRAL
        for candidata, display in self._palabras.items():
            if len(candidata) < LARGO_MINIMO or candidata[0] != clave[0]:
                continue
            ratio = SequenceMatcher(None, clave, candidata).ratio()
            if ratio >= puntaje:
                mejor, puntaje = display, ratio
        return mejor

    def corregir(self, texto: str) -> str:
        def sustituir(m: re.Match[str]) -> str:
            reemplazo = self._mejor(m.group(0))
            if reemplazo is None:
                return m.group(0)
            return reemplazo.capitalize() if m.group(0)[0].isupper() else reemplazo

        return PALABRA.sub(sustituir, texto)


def build_vocabulario(env: Mapping[str, str] = os.environ) -> Vocabulario | None:
    from business.catalogo.sheet import ENV_URL, SheetCatalogo

    if not env.get(ENV_URL) or (env.get("TRANSCRIBER") or "none").strip().lower() == "none":
        return None
    terminos: list[str] = []
    try:
        variantes = SheetCatalogo.from_env().listar_variantes()
    except Exception:
        return None
    for v in variantes:
        terminos += [v.modelo, v.categoria, v.subcategoria, v.color]
    return Vocabulario.desde_terminos(terminos)

import csv
import io
import os
import time
import unicodedata
import urllib.request
from collections.abc import Callable

from pydantic import ValidationError

from business.catalogo.fuente import FuenteNoDisponible, ItemStock, ResultadoStock, Variante
from business.catalogo.webhook import ENV_WEBHOOK_TOKEN, ENV_WEBHOOK_URL, EscritorStock, WebhookEscritor

CACHE_TTL_SECONDS = 60.0
FETCH_TIMEOUT_SECONDS = 5
ENV_URL = "CATALOGO_CSV_URL"


def normalizar(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    return " ".join(sin_tildes.lower().split())


def _raiz_categoria(texto: str) -> str:
    palabras = []
    for palabra in normalizar(texto).split():
        if len(palabra) > 3 and palabra.endswith("es"):
            palabra = palabra[:-2]
        elif len(palabra) > 3 and palabra.endswith("s"):
            palabra = palabra[:-1]
        palabras.append(palabra)
    return " ".join(palabras)


def raiz_color(color: str) -> str:
    base = normalizar(color)
    for sufijo in ("es", "s"):
        if base.endswith(sufijo) and len(base) > len(sufijo) + 2:
            base = base[: -len(sufijo)]
            break
    if base.endswith(("a", "o", "e")) and len(base) > 3:
        base = base[:-1]
    return base


def _fetch_http(url: str) -> str:
    with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8")


def _parse_fila(fila: dict[str, str | None]) -> Variante | None:
    foto = (fila.get("foto_url") or "").strip()
    try:
        return Variante(
            modelo_id=(fila.get("modelo_id") or "").strip(),
            modelo=(fila.get("modelo") or "").strip(),
            color=(fila.get("color") or "").strip().lower(),
            talle=(fila.get("talle") or "").strip(),
            unidades=int((fila.get("unidades") or "").strip()),
            precio=int((fila.get("precio") or "").strip()),
            categoria=(fila.get("categoria") or "").strip(),
            subcategoria=(fila.get("subcategoria") or "").strip(),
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
        escritor: EscritorStock | None = None,
    ) -> None:
        self._escritor = escritor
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
        webhook = os.environ.get(ENV_WEBHOOK_URL)
        escritor = WebhookEscritor(webhook, os.environ.get(ENV_WEBHOOK_TOKEN, "")) if webhook else None
        return cls(url, escritor=escritor)

    def _variantes(self) -> list[Variante]:
        now = self._clock()
        if self._cache is not None and now - self._cached_at < self._ttl:
            return self._cache
        try:
            variantes = parse_csv(self._fetch(self._url))
            if not variantes:
                raise ValueError("El catalogo no tiene filas validas")
            self._cache = variantes
            self._cached_at = now
        except Exception as exc:
            if self._cache is None:
                raise FuenteNoDisponible("No se pudo leer el catalogo") from exc
            self._cached_at = now
        return self._cache

    def buscar_variantes(
        self, modelo: str, color: str | None = None, talle: str | None = None
    ) -> list[Variante]:
        todas = self._variantes()
        consulta = normalizar(modelo)
        color_detectado: str | None = None
        exactas = [v for v in todas if normalizar(v.modelo) == consulta]
        if exactas:
            candidatas = exactas
        else:
            tokens = consulta.split()
            candidatas = [
                v for v in todas if tokens and all(t in normalizar(v.modelo) for t in tokens)
            ]
            if not candidatas and tokens:
                raices = {raiz_color(v.color) for v in todas}
                de_color = [t for t in tokens if raiz_color(t) in raices]
                resto = [t for t in tokens if t not in de_color]
                if len(de_color) == 1 and resto:
                    color_detectado = de_color[0]
                    candidatas = [
                        v
                        for v in todas
                        if all(t in normalizar(v.modelo) for t in resto)
                        and raiz_color(v.color) == raiz_color(color_detectado)
                    ]
        if color is not None:
            candidatas = [v for v in candidatas if raiz_color(v.color) == raiz_color(color)]
        if talle is not None:
            candidatas = [v for v in candidatas if normalizar(v.talle) == normalizar(talle)]
        return candidatas

    def listar_variantes(self, categoria: str | None = None) -> list[Variante]:
        todas = self._variantes()
        if categoria is None:
            return list(todas)
        raiz = _raiz_categoria(categoria)
        return [v for v in todas if _raiz_categoria(v.categoria) == raiz]

    def descontar_stock(self, items: list[ItemStock]) -> ResultadoStock:
        if self._escritor is None:
            raise FuenteNoDisponible("El catalogo no tiene escritura configurada")
        try:
            return self._escritor.descontar(items)
        finally:
            self._cache = None

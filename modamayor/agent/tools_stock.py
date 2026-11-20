import re

from pydantic import BaseModel, Field

from modamayor.agent.tools import Tool
from modamayor.agent.tools_catalog import MAX_UNITS
from modamayor.catalogo.fuente import FuenteCatalogo, Variante
from modamayor.catalogo.sheet import normalizar

CLIENT_MARK = "[RESPUESTA_AL_CLIENTE] "
STOCK_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el stock. Probá de nuevo en unos minutos."
STOCK_ASK_ALL = "Para chequear el stock necesito que me digas modelo, color, talle y cantidad. ¿Me los pasás?"
_STOCK_WORDS = {"tenes", "tienen", "tiene", "hay", "stock", "disponible", "disponibles", "disponibilidad", "queda", "quedan"}


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", normalizar(texto))


def _mencionada(palabra: str, dichos: set[str]) -> bool:
    return any(c in dichos for c in (palabra, palabra + "s", palabra + "es"))


def client_text(resultado: str) -> str | None:
    if resultado.startswith(CLIENT_MARK):
        return resultado[len(CLIENT_MARK):]
    return None


def es_consulta_stock(pregunta: str, fuente: FuenteCatalogo) -> bool:
    palabras = _palabras(pregunta)
    if not _STOCK_WORDS.intersection(palabras):
        return False
    if {"stock", "disponible", "disponibles", "disponibilidad"}.intersection(palabras):
        return True
    if {"precio", "cuanto", "sale", "cuesta", "envio", "envios"}.intersection(palabras):
        return False
    for palabra in palabras:
        if len(palabra) < 4 or palabra in _STOCK_WORDS:
            continue
        try:
            if fuente.buscar_variantes(palabra):
                return True
        except Exception:
            return True
    return False


class ConsultarStockArgs(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: str | None = Field(default=None, max_length=50, description="Color pedido, solo si lo dijo el cliente")
    talle: str | None = Field(default=None, max_length=20, description="Talle pedido, solo si lo dijo el cliente")
    cantidad: int | None = Field(
        default=None, ge=1, le=MAX_UNITS, description="Unidades pedidas, solo si el cliente las dijo. Nunca asumas 1"
    )


def _opciones(valores: list[str]) -> list[str]:
    vistos: dict[str, str] = {}
    for valor in valores:
        if valor.strip():
            vistos.setdefault(normalizar(valor), valor)
    return sorted(vistos.values(), key=normalizar)


def _filtrar(variantes: list[Variante], campo: str, pedido: str) -> list[Variante]:
    return [v for v in variantes if normalizar(getattr(v, campo)) == normalizar(pedido)]


def build_consultar_stock(fuente: FuenteCatalogo, pregunta: str = "") -> Tool:
    def consultar_stock(args: ConsultarStockArgs) -> str:
        """Responde si hay o no hay stock para la cantidad pedida, sin revelar el stock exacto. Si falta algun dato (color, talle o cantidad) lo pide y hay que preguntarselo al cliente. Args: modelo (solo el nombre, sin color ni talle), color (opcional), talle (opcional), cantidad (opcional, solo si el cliente la dijo)."""
        try:
            variantes = fuente.buscar_variantes(args.modelo)
        except Exception:
            return STOCK_DOWN_NOTICE
        if not variantes:
            return (
                f"No se encontro '{args.modelo}'. "
                "Reintenta una vez con solo el nombre del modelo, sin color ni talle. Si sigue sin aparecer, ese modelo no lo tenemos: decile al cliente que no lo tenemos y ofrecele ver el catalogo. No lo derives."
            )
        modelos = _opciones([v.modelo for v in variantes])
        if len(modelos) > 1:
            dichos = set(_palabras(pregunta))
            nombrados = [m for m in modelos if all(_mencionada(w, dichos) for w in _palabras(m))]
            if len(nombrados) == 1:
                variantes = [v for v in variantes if v.modelo == nombrados[0] or normalizar(v.modelo) == normalizar(nombrados[0])]
                modelos = nombrados
        if len(modelos) > 1:
            return CLIENT_MARK + "Tenemos más de un modelo así: " + ", ".join(modelos) + ". ¿Cuál te interesa" + ("?" if args.cantidad else " y cuántas unidades necesitás?")
        modelo = modelos[0]

        colores = _opciones([v.color for v in variantes])
        if colores and args.color is not None:
            variantes = _filtrar(variantes, "color", args.color)
            if not variantes:
                return CLIENT_MARK + f"{modelo} no viene en color {args.color}. Los colores disponibles son: {', '.join(colores)}. ¿Cuál querés?"
        talles = _opciones([v.talle for v in variantes])
        if talles and args.talle is not None:
            variantes = _filtrar(variantes, "talle", args.talle)
            if not variantes:
                return CLIENT_MARK + f"{modelo} no viene en talle {args.talle}. Los talles disponibles son: {', '.join(talles)}. ¿Cuál querés?"

        faltan: list[str] = []
        if len(colores) > 1 and args.color is None:
            faltan.append(f"color (opciones: {', '.join(colores)})")
        if len(talles) > 1 and args.talle is None:
            faltan.append(f"talle (opciones: {', '.join(talles)})")
        if args.cantidad is None:
            faltan.append("cantidad")
        if faltan:
            return CLIENT_MARK + f"Para chequear el stock de {modelo} necesito que me digas: {'; '.join(faltan)}. ¿Me los pasás?"

        total = sum(v.unidades for v in variantes)
        detalle = " ".join(p for p in (modelo, args.color or "", args.talle or "") if p)
        if total >= args.cantidad:
            return CLIENT_MARK + f"Sí, hay stock para {args.cantidad} unidades de {detalle}."
        return CLIENT_MARK + f"No, no hay stock para {args.cantidad} unidades de {detalle}."

    return Tool("consultar_stock", consultar_stock.__doc__ or "", ConsultarStockArgs, consultar_stock)

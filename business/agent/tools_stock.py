import re

from pydantic import BaseModel, Field

from business.agent.tools import NullableStr, Tool
from business.agent.tools_catalog import MAX_UNITS
from business.estado import EstadoCollector
from business.catalogo.fuente import FuenteCatalogo, Variante
from business.catalogo.sheet import normalizar

CLIENT_MARK = "[RESPUESTA_AL_CLIENTE] "
STOCK_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el stock. Probá de nuevo en unos minutos."
STOCK_ASK_ALL = "Para chequear el stock necesito que me digas modelo, color, talle y cantidad. ¿Me los pasás?"
_STOCK_WORDS = {"tenes", "tienen", "tiene", "hay", "stock", "disponible", "disponibles", "disponibilidad", "queda", "quedan"}

_FICHA_WORDS = {"tela", "telas", "medida", "medidas", "mide", "miden", "cm", "centimetros", "largo", "cintura", "cadera", "detalle", "detalles", "composicion", "material", "foto", "fotos", "imagen", "imagenes", "ver"}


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
    if _FICHA_WORDS.intersection(palabras):
        return False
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


TODOS_LOS_COLORES = {"todos", "todas", "todo", "cualquiera", "cualquier color", "todos los colores", "todas los colores"}


class ConsultarStockArgs(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: NullableStr = Field(default=None, max_length=50, description="Color pedido, solo si lo dijo el cliente")
    talle: NullableStr = Field(default=None, max_length=20, description="Talle pedido, solo si lo dijo el cliente")
    cantidad: int | None = Field(
        default=None, ge=1, le=MAX_UNITS, description="Unidades pedidas, solo si el cliente las dijo. Nunca asumas 1"
    )


def _opciones(valores: list[str]) -> list[str]:
    vistos: dict[str, str] = {}
    for valor in valores:
        if valor.strip():
            vistos.setdefault(normalizar(valor), valor)
    return sorted(vistos.values(), key=normalizar)


def sin_tela(valor: str | None, variantes: list[Variante], campo: str = "color") -> str | None:
    if valor is None:
        return None
    reales = {normalizar(getattr(v, campo)) for v in variantes}
    if normalizar(valor) in reales:
        return valor
    palabras = set(_palabras(valor))
    conocidas = {w for v in variantes for w in _palabras(v.modelo + " " + v.subcategoria.replace("-", " "))}
    if palabras and all(_mencionada(w, conocidas) or w in conocidas for w in palabras):
        return None
    return valor


def _stock_por_talle(variantes: list[Variante]) -> dict[str, int]:
    por_talle: dict[str, int] = {}
    nombres: dict[str, str] = {}
    for v in variantes:
        clave = normalizar(v.talle)
        nombres.setdefault(clave, v.talle)
        por_talle[clave] = por_talle.get(clave, 0) + v.unidades
    return {nombres[k]: n for k, n in sorted(por_talle.items(), key=lambda kv: _clave_talle(nombres[kv[0]]))}


def _clave_talle(talle: str) -> tuple[int, str]:
    m = re.search(r"\d+", talle)
    return (int(m.group()) if m else 0, talle)


def clave_talle(talle: str) -> str:
    texto = re.sub(r"\btalles?\b", " ", normalizar(talle)).strip()
    m = re.fullmatch(r"t?\s*(\d+)", texto)
    return f"t{m.group(1)}" if m else texto


def etiqueta_talle(talle: str) -> str:
    if re.search(r"\btalle\b", normalizar(talle)):
        return talle
    m = re.fullmatch(r"\s*t\s*(\d+)\s*", talle, re.IGNORECASE)
    return f"talle {m.group(1)}" if m else f"talle {talle}"


def _clave(campo: str, valor: str) -> str:
    return clave_talle(valor) if campo == "talle" else normalizar(valor)


def _filtrar(variantes: list[Variante], campo: str, pedido: str) -> list[Variante]:
    return [v for v in variantes if _clave(campo, getattr(v, campo)) == _clave(campo, pedido)]


_TALLE_EN_TEXTO = re.compile(r"\b(?:t|talle\s*)(\d+)\b")


def _singular(palabra: str) -> str:
    if len(palabra) > 4 and palabra.endswith("es"):
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def _palabras_de_modelos(variantes: list[Variante]) -> set[str]:
    palabras: set[str] = set()
    for v in variantes:
        for p in _palabras(normalizar(v.modelo)):
            palabras.add(p)
            palabras.add(_singular(p))
    return palabras


def _sobrante_es_otro_modelo(fuente: FuenteCatalogo, encontradas: list[Variante], sobrantes: list[str]) -> bool:
    listar = getattr(fuente, "listar_variantes", None)
    if not sobrantes or listar is None:
        return False
    try:
        conocidas = _palabras_de_modelos(listar())
    except Exception:
        return False
    propias = _palabras_de_modelos(encontradas)
    return any(
        (s in conocidas or _singular(s) in conocidas) and s not in propias and _singular(s) not in propias
        for s in sobrantes
    )


def buscar_modelo(fuente: FuenteCatalogo, texto: str) -> tuple[list[Variante], list[str], str | None]:
    variantes = fuente.buscar_variantes(texto)
    if variantes:
        return variantes, [], None
    normal = normalizar(texto)
    m = _TALLE_EN_TEXTO.search(normal)
    talle = f"T{m.group(1)}" if m else None
    tokens = [t for t in _palabras(normal) if t not in {"talle", "talles"} and not re.fullmatch(r"t?\d+", t)]
    singulares = [_singular(t) for t in tokens]
    for n in range(len(tokens), 0, -1):
        for base in (tokens, singulares):
            variantes = fuente.buscar_variantes(" ".join(base[:n]))
            if variantes:
                sobrantes = tokens[n:]
                if _sobrante_es_otro_modelo(fuente, variantes, sobrantes):
                    return [], [], talle
                return variantes, sobrantes, talle
    return [], [], talle


def build_consultar_stock(
    fuente: FuenteCatalogo, pregunta: str = "", estado: EstadoCollector | None = None
) -> Tool:
    def consultar_stock(args: ConsultarStockArgs) -> str:
        """Informa el stock de un modelo. Sin talle devuelve el stock de cada talle (con la cantidad, solo los talles que alcanzan). Con talle y cantidad dice si alcanza. Si falta el color y hay varios lo pide. El color es solo un color (negro, marino, beige), nunca la tela (bengalina, engomado). Args: modelo (solo el nombre, sin color ni talle), color (opcional), talle (opcional), cantidad (siempre que el cliente haya dicho un numero de unidades). No la uses para comprar: si el cliente quiere llevar prendas, usa armar_borrador_pedido."""
        try:
            variantes, _, _ = buscar_modelo(fuente, args.modelo)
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
        pedido = None if args.color is not None and normalizar(args.color) in TODOS_LOS_COLORES else args.color
        color = sin_tela(pedido, variantes, "color")
        if colores and color is not None:
            variantes = _filtrar(variantes, "color", color)
            if not variantes:
                return CLIENT_MARK + f"{modelo} no viene en color {color}. Los colores disponibles son: {', '.join(c.lower() for c in colores)}. ¿Cuál querés?"
        talle = args.talle
        talles = _opciones([v.talle for v in variantes])
        if talles and talle is not None:
            variantes = _filtrar(variantes, "talle", talle)
            if not variantes:
                return CLIENT_MARK + f"{modelo} no viene en talle {talle}. Los talles disponibles son: {', '.join(talles)}. ¿Cuál querés?"

        if len(colores) > 1 and color is None:
            return CLIENT_MARK + f"Para chequear el stock de {modelo} necesito que me digas el color (opciones: {', '.join(c.lower() for c in colores)}). ¿Cuál querés?"

        talle_real = variantes[0].talle if talle is not None else None
        if estado is not None:
            estado.reportar(modelo=modelo, color=color, talle=talle_real, cantidad=args.cantidad)
        detalle = " ".join(p for p in (modelo, color or "", etiqueta_talle(talle_real) if talle_real else "") if p)
        if len(talles) > 1 and talle is None:
            por_talle = _stock_por_talle(variantes)
            if args.cantidad is None:
                listado = ", ".join(f"{t}: {n}" for t, n in por_talle.items())
                return CLIENT_MARK + f"Stock de {detalle} por talle: {listado}. ¿Cuántas unidades y de qué talle necesitás?"
            alcanzan = {t: n for t, n in por_talle.items() if n >= args.cantidad}
            if alcanzan:
                listado = ", ".join(f"{t} ({n})" for t, n in alcanzan.items())
                return CLIENT_MARK + f"Talles de {detalle} con stock para {args.cantidad} unidades o más: {listado}."
            listado = ", ".join(f"{t}: {n}" for t, n in por_talle.items())
            total_talles = sum(por_talle.values())
            if total_talles >= args.cantidad:
                return CLIENT_MARK + f"Ningún talle de {detalle} llega solo a {args.cantidad} unidades, pero sumando todos los talles hay {total_talles} (por talle: {listado}). Se puede llevar surtido, decime cuántas de cada talle."
            return CLIENT_MARK + f"Ningún talle de {detalle} llega a {args.cantidad} unidades y entre todos los talles hay {total_talles}. Stock por talle: {listado}."

        if args.cantidad is None:
            unidades = sum(v.unidades for v in variantes)
            return CLIENT_MARK + f"Hay {unidades} unidades de {detalle}. ¿Cuántas necesitás?"

        total = sum(v.unidades for v in variantes)
        if total >= args.cantidad:
            return CLIENT_MARK + f"Sí, hay stock para {args.cantidad} unidades de {detalle}."
        return CLIENT_MARK + f"No, no hay stock para {args.cantidad} unidades de {detalle}."

    return Tool("consultar_stock", consultar_stock.__doc__ or "", ConsultarStockArgs, consultar_stock)

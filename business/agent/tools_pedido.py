from pydantic import BaseModel, Field

from business.agent.tools import Tool
from business.agent.tools_catalog import MAX_UNITS
from business.agent.tools_stock import CLIENT_MARK, _filtrar, buscar_modelo, clave_talle, etiqueta_talle, _mencionada, _opciones, _palabras, _stock_por_talle, sin_tela
from business.catalogo.fuente import FuenteCatalogo, Variante
from business.catalogo.sheet import normalizar
from wabot.orders import OrderStore, PedidoItem

PEDIDO_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el catálogo para armar el pedido. Probá de nuevo en unos minutos."
MAX_ITEMS = 10


class ItemPedido(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: str | None = Field(default=None, min_length=1, max_length=50, description="Color que dijo el cliente, nunca la tela (bengalina, engomado). Omitir si no lo dijo")
    talle: str | None = Field(default=None, min_length=1, max_length=20, description="Talle que dijo el cliente. Omitir si no lo dijo")
    cantidad: int = Field(ge=1, le=MAX_UNITS, description="Unidades que dijo el cliente")


class ArmarBorradorArgs(BaseModel):
    items: list[ItemPedido] = Field(min_length=1, max_length=MAX_ITEMS, description="Prendas del pedido con modelo, color, talle y cantidad")


def _modelo(variantes: list[Variante], pregunta: str) -> tuple[list[Variante], list[str]]:
    modelos = _opciones([v.modelo for v in variantes])
    if len(modelos) > 1:
        dichos = set(_palabras(pregunta))
        nombrados = [m for m in modelos if all(_mencionada(w, dichos) for w in _palabras(m))]
        if len(nombrados) == 1:
            variantes = [v for v in variantes if normalizar(v.modelo) == normalizar(nombrados[0])]
            modelos = nombrados
    return variantes, modelos


def build_armar_borrador(fuente: FuenteCatalogo, orders: OrderStore, conversacion: str, pregunta: str = "") -> Tool:
    def resolver(item: ItemPedido) -> tuple[PedidoItem | None, str | None]:
        variantes, sobrantes, talle_dicho = buscar_modelo(fuente, item.modelo)
        if not variantes:
            return None, f"No tenemos '{item.modelo}'."
        variantes, modelos = _modelo(variantes, pregunta)
        if len(modelos) > 1:
            return None, f"'{item.modelo}' puede ser: {', '.join(modelos)}. ¿Cuál querés?"
        modelo = modelos[0]
        colores = _opciones([v.color for v in variantes])
        color_dicho = item.color
        if color_dicho is None and sobrantes:
            color_dicho = next((c for c in colores if normalizar(c) in set(sobrantes)), None)
        color = sin_tela(color_dicho, variantes, "color")
        if color is not None:
            variantes = _filtrar(variantes, "color", color)
            if not variantes:
                return None, f"{modelo} no viene en color {color}. Colores: {', '.join(colores)}."
        elif len(colores) > 1:
            return None, f"Falta el color de {modelo}. Colores: {', '.join(colores)}."
        talles = _opciones([v.talle for v in variantes])
        talle_pedido = item.talle if item.talle is not None else talle_dicho
        if talle_pedido is not None:
            variantes = _filtrar(variantes, "talle", talle_pedido)
            if not variantes:
                return None, f"{modelo} no viene en talle {talle_pedido}. Talles: {', '.join(talles)}."
        elif len(talles) > 1:
            por_talle = _stock_por_talle(variantes)
            alcanzan = ", ".join(f"{t} ({n})" for t, n in por_talle.items() if n >= item.cantidad)
            if alcanzan:
                return None, f"Falta el talle de {modelo}. Talles con stock para {item.cantidad}: {alcanzan}."
            todos = ", ".join(f"{t}: {n}" for t, n in por_talle.items())
            return None, f"Falta el talle de {modelo} y ninguno llega a {item.cantidad} unidades. Stock por talle: {todos}."
        return (
            PedidoItem(
                modelo=modelo,
                color=variantes[0].color,
                talle=variantes[0].talle,
                cantidad=item.cantidad,
                precio=variantes[0].precio,
            ),
            None,
        )

    def disponible(item: PedidoItem) -> int:
        variantes = fuente.buscar_variantes(item.modelo)
        variantes = [
            v
            for v in variantes
            if normalizar(v.modelo) == normalizar(item.modelo)
            and normalizar(v.color) == normalizar(item.color)
            and clave_talle(v.talle) == clave_talle(item.talle)
        ]
        return sum(v.unidades for v in variantes)

    def armar_borrador_pedido(args: ArmarBorradorArgs) -> str:
        """Arma el borrador del pedido con los items que el cliente pidio y le muestra el resumen con el total para que lo confirme. Usala apenas el cliente diga modelo y cantidad. El color y el talle son opcionales: si el modelo tiene un solo color o talle se completan solos, y si faltan la tool devuelve las opciones con stock para que se las preguntes. El color nunca es la tela. No confirma nada: el cliente confirma con un si. Args: items (lista de modelo, color, talle y cantidad)."""
        try:
            resueltos: list[PedidoItem] = []
            errores: list[str] = []
            for item in args.items:
                resuelto, error = resolver(item)
                if error:
                    errores.append(error)
                elif resuelto:
                    resueltos.append(resuelto)
            agrupados: dict[tuple[str, str, str], PedidoItem] = {}
            for r in resueltos:
                clave = (normalizar(r.modelo), normalizar(r.color), normalizar(r.talle))
                previo = agrupados.get(clave)
                agrupados[clave] = r if previo is None else r.model_copy(update={"cantidad": previo.cantidad + r.cantidad})
            for r in agrupados.values():
                if disponible(r) < r.cantidad:
                    errores.append(f"No hay stock suficiente de {r.modelo} {r.color} {r.talle} para {r.cantidad} unidades (hay {disponible(r)}).")
        except Exception:
            return PEDIDO_DOWN_NOTICE
        if errores:
            return CLIENT_MARK + " ".join(errores) + " No armé el pedido. ¿Querés ajustarlo?"
        items = list(agrupados.values())
        total = sum(i.cantidad * i.precio for i in items)
        orders.crear_borrador(conversacion, items, total)
        lineas = "\n".join(f"- {i.modelo} {i.color} {etiqueta_talle(i.talle)}: {i.cantidad} x ${i.precio} = ${i.cantidad * i.precio}" for i in items)
        return CLIENT_MARK + f"Armé tu pedido:\n{lineas}\nTotal: ${total}\n¿Lo confirmás? Respondé sí para enviarlo a aprobación o no para cancelarlo."

    return Tool("armar_borrador_pedido", armar_borrador_pedido.__doc__ or "", ArmarBorradorArgs, armar_borrador_pedido)

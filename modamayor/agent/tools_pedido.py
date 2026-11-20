from pydantic import BaseModel, Field

from modamayor.agent.tools import Tool
from modamayor.agent.tools_catalog import MAX_UNITS
from modamayor.agent.tools_stock import CLIENT_MARK, _filtrar, _mencionada, _opciones, _palabras
from modamayor.catalogo.fuente import FuenteCatalogo, Variante
from modamayor.catalogo.sheet import normalizar
from wabot.orders import OrderStore, PedidoItem

PEDIDO_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el catálogo para armar el pedido. Probá de nuevo en unos minutos."
MAX_ITEMS = 10


class ItemPedido(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: str = Field(min_length=1, max_length=50, description="Color que dijo el cliente")
    talle: str = Field(min_length=1, max_length=20, description="Talle que dijo el cliente")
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
        variantes = fuente.buscar_variantes(item.modelo)
        if not variantes:
            return None, f"No tenemos '{item.modelo}'."
        variantes, modelos = _modelo(variantes, pregunta)
        if len(modelos) > 1:
            return None, f"'{item.modelo}' puede ser: {', '.join(modelos)}. ¿Cuál querés?"
        modelo = modelos[0]
        colores = _opciones([v.color for v in variantes])
        variantes = _filtrar(variantes, "color", item.color)
        if not variantes:
            return None, f"{modelo} no viene en color {item.color}. Colores: {', '.join(colores)}."
        talles = _opciones([v.talle for v in variantes])
        variantes = _filtrar(variantes, "talle", item.talle)
        if not variantes:
            return None, f"{modelo} no viene en talle {item.talle}. Talles: {', '.join(talles)}."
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
            and normalizar(v.talle) == normalizar(item.talle)
        ]
        return sum(v.unidades for v in variantes)

    def armar_borrador_pedido(args: ArmarBorradorArgs) -> str:
        """Arma el borrador del pedido con los items que el cliente pidio y le muestra el resumen con el total para que lo confirme. Solo usala cuando el cliente dijo modelo, color, talle y cantidad de cada prenda. No confirma nada: el cliente confirma con un si. Args: items (lista de modelo, color, talle y cantidad)."""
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
                    errores.append(f"No hay stock suficiente de {r.modelo} {r.color} {r.talle} para {r.cantidad} unidades.")
        except Exception:
            return PEDIDO_DOWN_NOTICE
        if errores:
            return CLIENT_MARK + " ".join(errores) + " No armé el pedido. ¿Querés ajustarlo?"
        items = list(agrupados.values())
        total = sum(i.cantidad * i.precio for i in items)
        orders.crear_borrador(conversacion, items, total)
        lineas = "\n".join(f"- {i.cantidad} x {i.modelo} {i.color} {i.talle}: ${i.cantidad * i.precio}" for i in items)
        return CLIENT_MARK + f"Armé tu pedido:\n{lineas}\nTotal: ${total}\n¿Lo confirmás? Respondé sí para enviarlo a aprobación o no para cancelarlo."

    return Tool("armar_borrador_pedido", armar_borrador_pedido.__doc__ or "", ArmarBorradorArgs, armar_borrador_pedido)

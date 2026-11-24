from pydantic import BaseModel, Field

from business.agent.surtido import repartir
from business.agent.tools import NullableStr, Tool
from business.agent.tools_catalog import MAX_UNITS
from business.agent.tools_stock import _TALLE_EN_TEXTO, CLIENT_MARK, _filtrar, buscar_modelo, clave_talle, etiqueta_talle, _mencionada, _opciones, _palabras, _stock_por_talle, sin_tela
from business.catalogo.fuente import FuenteCatalogo, Variante
from business.catalogo.sheet import normalizar
from business.estado import EstadoCollector
from wabot.orders import OrderStore, PedidoItem

PEDIDO_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el catálogo para armar el pedido. Probá de nuevo en unos minutos."
MAX_ITEMS = 10
FALTANTE = "\x00faltante\x00"
MAX_VARIANTES = 12


class ItemPedido(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: NullableStr = Field(default=None, min_length=1, max_length=50, description="Color que dijo el cliente, nunca la tela (bengalina, engomado). Omitir si no lo dijo")
    talle: NullableStr = Field(default=None, min_length=1, max_length=20, description="Talle que dijo el cliente. Omitir si no lo dijo")
    cantidad: int = Field(ge=1, le=MAX_UNITS, description="Unidades que dijo el cliente")
    surtido: bool = Field(default=False, description="true si el cliente pidio surtido, variado, de todos los colores, o una cantidad sin decir color. El codigo reparte los colores")
    uno_por_variante: bool = Field(default=False, description="true si el cliente pidio uno por talle y color, una de cada una, uno de cada. El codigo arma 1 unidad de cada talle y color con stock. Si dijo un color, solo ese. Pasar cantidad=1")
    aceptar_menos: bool = Field(default=False, description="true solo si la tool aviso que no alcanza el stock y el cliente acepto armar con lo que hay")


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


def _talle_en_pregunta(pregunta: str) -> str | None:
    dichos = set(_TALLE_EN_TEXTO.findall(normalizar(pregunta)))
    return dichos.pop() if len(dichos) == 1 else None


def build_armar_borrador(
    fuente: FuenteCatalogo,
    orders: OrderStore,
    conversacion: str,
    pregunta: str = "",
    estado: EstadoCollector | None = None,
) -> Tool:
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
        talle_pedido = item.talle or talle_dicho or _talle_en_pregunta(pregunta)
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

    def resolver_surtido(item: ItemPedido) -> tuple[list[PedidoItem], str | None, str | None]:
        variantes, _, talle_dicho = buscar_modelo(fuente, item.modelo)
        if not variantes:
            return [], f"No tenemos '{item.modelo}'.", None
        variantes, modelos = _modelo(variantes, pregunta)
        talles = _opciones([v.talle for v in variantes])
        talle_pedido = item.talle or talle_dicho or _talle_en_pregunta(pregunta)
        if talle_pedido is not None:
            variantes = _filtrar(variantes, "talle", talle_pedido)
            if not variantes:
                return [], f"{', '.join(modelos)} no viene en talle {talle_pedido}. Talles: {', '.join(talles)}.", None
        elif len(talles) > 1:
            return [], f"Falta el talle de {', '.join(modelos)}. Talles: {', '.join(talles)}.", None
        por_clave: dict[tuple[str, str], list[Variante]] = {}
        for v in variantes:
            if v.unidades > 0:
                por_clave.setdefault((v.modelo, v.color), []).append(v)
        nombre = ", ".join(modelos)
        if not por_clave:
            return [], f"No hay stock de {nombre} para armar el surtido.", None
        grupos = list(por_clave.values())
        stocks = [sum(v.unidades for v in g) for g in grupos]
        total = sum(stocks)
        cantidad = item.cantidad
        if total < cantidad:
            if not item.aceptar_menos:
                return [], f"{FALTANTE}Solo hay {total} unidades de {nombre} en total, no alcanza para {cantidad}. ¿Querés que lo arme con {total}?", None
            cantidad = total
        reparto = repartir(cantidad, stocks)
        items = [
            PedidoItem(modelo=g[0].modelo, color=g[0].color, talle=g[0].talle, cantidad=n, precio=g[0].precio)
            for g, n in zip(grupos, reparto)
            if n > 0
        ]
        nota = None
        if len(grupos) == 1:
            nota = f"{grupos[0][0].modelo} solo viene en {grupos[0][0].color} con stock, se arma todo en ese color."
        return items, None, nota

    def resolver_uno_por_variante(item: ItemPedido) -> tuple[list[PedidoItem], str | None]:
        variantes, _, _ = buscar_modelo(fuente, item.modelo)
        if not variantes:
            return [], f"No tenemos '{item.modelo}'."
        variantes, modelos = _modelo(variantes, pregunta)
        if len(modelos) > 1:
            return [], f"'{item.modelo}' puede ser: {', '.join(modelos)}. ¿Cuál querés?"
        nombre = modelos[0]
        colores = _opciones([v.color for v in variantes])
        color = sin_tela(item.color, variantes, "color")
        if color is not None:
            variantes = _filtrar(variantes, "color", color)
            if not variantes:
                return [], f"{nombre} no viene en color {color}. Colores: {', '.join(colores)}."
        con_stock = [v for v in variantes if v.unidades > 0]
        if not con_stock:
            return [], f"No hay stock de {nombre}{f' en {color}' if color else ''}."
        if len(con_stock) > MAX_VARIANTES:
            return [], f"{nombre} tiene {len(con_stock)} combinaciones de talle y color, son demasiadas para una por cada una. Decime un color o un talle."
        return [PedidoItem(modelo=v.modelo, color=v.color, talle=v.talle, cantidad=1, precio=v.precio) for v in con_stock], None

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
        """Arma el borrador del pedido con los items que el cliente pidio y le muestra el resumen con el total para que lo confirme. Usala apenas el cliente diga modelo y cantidad. El color y el talle son opcionales: si el modelo tiene un solo color o talle se completan solos, y si faltan la tool devuelve las opciones con stock para que se las preguntes. El color nunca es la tela. Si el cliente pide surtido, variado, de todos los colores o una cantidad sin color, pasa surtido=true y el codigo reparte parejo entre los colores con stock, nunca lo repartas vos. Si el cliente pide uno por talle y color, una de cada una o uno de cada, pasa uno_por_variante=true con cantidad=1: el codigo arma 1 unidad de cada talle y color con stock (solo del color si lo dijo). Si la tool avisa que no alcanza el stock, contale al cliente y solo si acepta llamala de nuevo con aceptar_menos=true. No confirma nada: el cliente confirma con un si. Args: items (lista de modelo, color, talle, cantidad, surtido, uno_por_variante, aceptar_menos)."""
        try:
            resueltos: list[PedidoItem] = []
            errores: list[str] = []
            notas: list[str] = []
            for item in args.items:
                if item.uno_por_variante:
                    varios, error = resolver_uno_por_variante(item)
                    if error:
                        errores.append(error)
                    resueltos.extend(varios)
                    continue
                if item.surtido:
                    varios, error, nota = resolver_surtido(item)
                    if error:
                        errores.append(error)
                    resueltos.extend(varios)
                    if nota:
                        notas.append(nota)
                    continue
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
            faltantes = [e.replace(FALTANTE, "") for e in errores if e.startswith(FALTANTE)]
            if len(faltantes) == len(errores):
                return CLIENT_MARK + " ".join(faltantes)
            limpios = [e.replace(FALTANTE, "") for e in errores]
            return CLIENT_MARK + " ".join(limpios) + " No armé el pedido. ¿Querés ajustarlo?"
        items = list(agrupados.values())
        total = sum(i.cantidad * i.precio for i in items)
        orders.crear_borrador(conversacion, items, total)
        if estado is not None:
            modo = (
                "uno_por_variante" if any(i.uno_por_variante for i in args.items)
                else "surtido" if any(i.surtido for i in args.items)
                else None
            )
            for nombre in dict.fromkeys(i.modelo for i in items):
                propios = [i for i in items if i.modelo == nombre]
                estado.reportar(
                    modelo=nombre,
                    colores=[i.color for i in propios],
                    talles=[i.talle for i in propios],
                    cantidad=sum(i.cantidad for i in propios),
                    modo=modo,
                )
        lineas = "\n".join(f"- {i.modelo} {i.color} {etiqueta_talle(i.talle)}: {i.cantidad} x ${i.precio} = ${i.cantidad * i.precio}" for i in items)
        aviso = "".join(f"{n}\n" for n in notas)
        return CLIENT_MARK + f"Armé tu pedido:\n{lineas}\n{aviso}Total: ${total}\n¿Lo confirmás? Respondé sí para enviarlo a aprobación o no para cancelarlo."

    return Tool("armar_borrador_pedido", armar_borrador_pedido.__doc__ or "", ArmarBorradorArgs, armar_borrador_pedido)

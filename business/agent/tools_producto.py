from pydantic import BaseModel, Field

from typing import Protocol

from business.agent.fotos_enviadas import FotosEnviadas
from business.agent.media import MediaCollector
from business.agent.tools import NullableStr, Tool
from business.agent.tools_stock import TODOS_LOS_COLORES, _mencionada, _opciones, _palabras
from business.catalogo.fuente import FuenteCatalogo, Variante
from business.catalogo.sheet import normalizar, raiz_color
from business.estado import EstadoCollector
from business.respuesta import Imagen

PRODUCTO_DOWN_NOTICE = "Ahora no puedo consultar el catalogo. Pedile al cliente que pruebe de nuevo en unos minutos."


class FotosPorColor(Protocol):
    def fotos_de(self, modelo_id: str, color: str) -> tuple[list[str], bool]: ...


class ProductoItem(BaseModel):
    modelo: str = Field(min_length=1, max_length=100, description="Solo el nombre del modelo, sin color ni talle")
    color: NullableStr = Field(default=None, max_length=50, description="Color pedido, solo si lo dijo el cliente")


class MostrarProductoArgs(BaseModel):
    items: list[ProductoItem] = Field(min_length=1, max_length=3, description="Prendas de las que el cliente pidio fotos")


def _colores_con_stock(variantes: list[Variante]) -> list[str]:
    return _opciones([v.color for v in variantes if v.unidades > 0])


def _filtrar_color(variantes: list[Variante], pedido: str) -> list[Variante]:
    raiz = raiz_color(pedido)
    return [v for v in variantes if raiz_color(v.color) == raiz]


def _caption(modelo: str, color: str, precio: int) -> str:
    return f"{modelo} {color} - ${precio}".replace("  ", " ")


def build_mostrar_producto(
    fuente: FuenteCatalogo,
    collector: MediaCollector,
    fotos: FotosPorColor | None = None,
    enviadas: FotosEnviadas | None = None,
    conversacion: str = "default",
    pregunta: str = "",
    estado: EstadoCollector | None = None,
) -> Tool:
    dichos = set(_palabras(pregunta))
    raices = {raiz_color(p) for p in dichos}

    def _color_dicho(item: ProductoItem) -> ProductoItem:
        if not pregunta or item.color is None or normalizar(item.color) in TODOS_LOS_COLORES:
            return item
        if any(_mencionada(p, dichos) or raiz_color(p) in raices for p in _palabras(item.color)):
            return item
        return ProductoItem(modelo=item.modelo, color=None)

    def _unir_color_al_modelo(item: ProductoItem) -> ProductoItem:
        if item.color is None or normalizar(item.color) in TODOS_LOS_COLORES:
            return item
        base = fuente.buscar_variantes(item.modelo)
        if base and _filtrar_color(base, item.color):
            return item
        unido = f"{item.modelo} {item.color}"
        if fuente.buscar_variantes(unido):
            return ProductoItem(modelo=unido, color=None)
        palabras = item.modelo.split()
        for k in range(len(palabras) - 1, 0, -1):
            hermano = f"{' '.join(palabras[:k])} {item.color}"
            encontrados = fuente.buscar_variantes(hermano)
            if encontrados and (not base or len(_opciones([v.modelo for v in encontrados])) == 1):
                return ProductoItem(modelo=hermano, color=None)
        return item

    def de_la_hoja(modelo_id: str, color: str) -> tuple[list[str], bool]:
        if fotos is None:
            return [], False
        return fotos.fotos_de(modelo_id, color)

    def enviar_hoja(modelo: str, color: str | None, urls: list[str], es_ref: bool, precio: int) -> str:
        etiqueta = f"{modelo} {color}".strip() if color else modelo
        pendientes = enviadas.pendientes(conversacion, modelo, color, urls) if enviadas else urls
        if not pendientes:
            return f"Las fotos de {etiqueta} ya se enviaron hace poco a este cliente, no se reenvian. Decile que ya se las mandaste y ofrecele otra prenda o color."
        if enviadas:
            cupo = enviadas.cupo(conversacion)
            if cupo == 0:
                return f"Se alcanzo el limite de fotos por ahora ({enviadas.limite} cada {enviadas.ttl_minutos} minutos), no se envio ninguna de {etiqueta}. Decile al cliente que puede pedir mas en unos minutos."
            pendientes = pendientes[:cupo]
        caption = _caption(modelo, color or "", precio)
        if es_ref:
            caption += " (foto de referencia)"
        aceptadas: list[str] = []
        for i, url in enumerate(pendientes):
            if collector.agregar(Imagen(url, caption if i == 0 else "")):
                aceptadas.append(url)
        if not aceptadas:
            return f"Las fotos de {etiqueta} no se pudieron enviar en este mensaje (tope de fotos)."
        if enviadas:
            enviadas.registrar(conversacion, modelo, color, aceptadas)
        if estado is not None:
            estado.reportar(modelo=modelo, color=color)
        nota = " Son fotos de referencia, no de ese color exacto: aclaraselo al cliente." if es_ref else ""
        return f"Se envian {len(aceptadas)} fotos de {etiqueta} con su precio.{nota} No escribas URLs ni epigrafes."

    def _color_compartido(items: list[ProductoItem]) -> list[ProductoItem]:
        colores = {
            raiz_color(i.color) for i in items
            if i.color is not None and normalizar(i.color) not in TODOS_LOS_COLORES
        }
        if len(colores) != 1:
            return items
        pedido = next(i.color for i in items if i.color is not None and raiz_color(i.color) in colores)
        out: list[ProductoItem] = []
        for i in items:
            if i.color is None:
                base = fuente.buscar_variantes(i.modelo)
                con_color = _filtrar_color(base, pedido or "") if base else []
                if con_color:
                    modelos = _opciones([x.modelo for x in con_color])
                    nombre = modelos[0] if len(modelos) == 1 else i.modelo
                    i = ProductoItem(modelo=nombre, color=pedido)
            out.append(i)
        return out

    def procesar(item: ProductoItem) -> str:
        variantes = fuente.buscar_variantes(item.modelo)
        if not variantes:
            return f"No se encontro '{item.modelo}': no lo tenemos. Decile al cliente que no lo tenemos y ofrecele ver el catalogo. No lo derives."
        modelos = _opciones([v.modelo for v in variantes])
        if len(modelos) > 1 and item.color is not None and normalizar(item.color) not in TODOS_LOS_COLORES:
            con_color = [v for v in _filtrar_color(variantes, item.color) if v.unidades > 0]
            if not con_color:
                colores = _colores_con_stock(variantes)
                return f"'{item.modelo}' no viene en color {item.color} con stock en ningun modelo. Colores con stock: {', '.join(colores) or 'ninguno'}. Modelos (no son colores): {', '.join(modelos)}. No se envio foto. Ofrecele al cliente esos colores, no lo derives."
            modelos_con_color = _opciones([v.modelo for v in con_color])
            if len(modelos_con_color) == 1:
                variantes = [v for v in variantes if v.modelo == modelos_con_color[0]]
            modelos = modelos_con_color
        if len(modelos) > 1:
            return f"'{item.modelo}' puede ser mas de un modelo: {', '.join(modelos)}. Preguntale al cliente cual, no se envio ninguna foto."
        modelo = modelos[0]
        modelo_id = variantes[0].modelo_id
        con_stock = _colores_con_stock(variantes)
        if item.color is not None and normalizar(item.color) in TODOS_LOS_COLORES:
            return enviar_todos(modelo, modelo_id, variantes)
        if item.color is not None:
            elegidas = _filtrar_color(variantes, item.color)
            if not elegidas:
                return f"{modelo} no viene en color {item.color}. Colores con stock: {', '.join(con_stock) or 'ninguno'}. No se envio foto. Preguntale al cliente si quiere otro color, no lo derives."
            color = elegidas[0].color
            if not any(v.unidades > 0 for v in elegidas):
                return f"{modelo} {color} no esta disponible por ahora, no se envio foto. Colores con stock: {', '.join(con_stock) or 'ninguno'}."
            return enviar(modelo, modelo_id, [v for v in elegidas if v.unidades > 0])
        if len(con_stock) == 0:
            return f"{modelo} no tiene stock por ahora, no se envio foto."
        if len(con_stock) > 1:
            return enviar_primeras(modelo, modelo_id, variantes, con_stock)
        return enviar(modelo, modelo_id, [v for v in variantes if v.unidades > 0])

    def enviar_primeras(modelo: str, modelo_id: str, variantes: list[Variante], con_stock: list[str]) -> str:
        partes: list[str] = []
        sin_foto: list[str] = []
        for color in con_stock:
            urls, es_ref = de_la_hoja(modelo_id, color)
            if not urls:
                sin_foto.append(color)
                continue
            precio = next(v.precio for v in _filtrar_color(variantes, color) if v.unidades > 0)
            partes.append(enviar_hoja(modelo, color, urls[:1], es_ref, precio))
        if sin_foto:
            partes.append(f"{modelo} {', '.join(sin_foto)} no tiene foto cargada. Respondele con texto.")
        if not any(c for c in con_stock if c not in sin_foto):
            return f"{modelo} viene en varios colores. Colores con stock: {', '.join(con_stock)}. No se envio ninguna foto, preguntale al cliente cual quiere ver."
        return "\n".join(partes)

    def enviar_todos(modelo: str, modelo_id: str, variantes: list[Variante]) -> str:
        por_color: dict[str, Variante] = {}
        for var in variantes:
            if var.unidades > 0:
                por_color.setdefault(raiz_color(var.color), var)
        if not por_color:
            return f"{modelo} no tiene stock por ahora, no se envio foto."
        return "\n".join(enviar(modelo, modelo_id, [var]) for var in por_color.values())

    def enviar(modelo: str, modelo_id: str, variantes: list[Variante]) -> str:
        color = variantes[0].color
        urls, es_ref = de_la_hoja(modelo_id, color)
        if not urls:
            return f"{modelo} {color} no tiene foto cargada. Respondele con texto."
        return enviar_hoja(modelo, color, urls, es_ref, variantes[0].precio)

    def mostrar_producto(args: MostrarProductoArgs) -> str:
        """Envia al cliente la foto de una o mas prendas. Usala cuando el cliente pida fotos. Pasa todas las prendas pedidas en una sola llamada. Args: items (lista de 1 a 3 con modelo y color opcional). El codigo agrega epigrafe con precio, no escribas URLs."""
        try:
            items = _color_compartido([_unir_color_al_modelo(_color_dicho(i)) for i in args.items])
            partes = [procesar(item) for item in items]
        except Exception:
            return PRODUCTO_DOWN_NOTICE
        if collector.descartadas:
            partes.append(f"Aclaración: mostré {len(collector.imagenes())} de {collector.total} fotos, ofrecé el resto al cliente.")
        return "\n".join(partes)

    return Tool("mostrar_producto", mostrar_producto.__doc__ or "", MostrarProductoArgs, mostrar_producto)

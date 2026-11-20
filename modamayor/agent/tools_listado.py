import os

from pydantic import BaseModel, Field

from modamayor.agent.tools import Tool
from modamayor.agent.tools_producto import _colores_con_stock
from modamayor.agent.tools_stock import CLIENT_MARK, _opciones
from modamayor.catalogo.fuente import FuenteCatalogo, Variante
from modamayor.catalogo.sheet import normalizar

ENV_WEB_URL = "SISTAR_WEB_URL"
DEFAULT_WEB_URL = "https://webpagetemplate-kappa.vercel.app/"
LISTADO_CLOSING = "Las fotos las mando por prenda: decime cuál querés ver."
LISTADO_DOWN_NOTICE = CLIENT_MARK + "Ahora no puedo consultar el catálogo. Probá de nuevo en unos minutos."


class ListarCatalogoArgs(BaseModel):
    categoria: str | None = Field(
        default=None,
        max_length=60,
        description="Categoría pedida por el cliente, solo si la nombró. Sin categoría lista todo el catálogo",
    )


def _web_url() -> str:
    return os.environ.get(ENV_WEB_URL) or DEFAULT_WEB_URL


def _lineas_modelos(variantes: list[Variante]) -> list[str]:
    por_modelo: dict[str, list[Variante]] = {}
    for v in variantes:
        por_modelo.setdefault(v.modelo, []).append(v)
    lineas = []
    for modelo, items in por_modelo.items():
        con_stock = [v for v in items if v.unidades > 0]
        if not con_stock:
            continue
        precio = min(v.precio for v in con_stock)
        lineas.append(f"{modelo} - ${precio} - {', '.join(_colores_con_stock(items))}")
    return lineas


def _agrupar(variantes: list[Variante]) -> dict[str, list[str]]:
    por_categoria: dict[str, list[Variante]] = {}
    for v in variantes:
        por_categoria.setdefault(v.categoria, []).append(v)
    grupos = {}
    for categoria in sorted(por_categoria, key=normalizar):
        lineas = _lineas_modelos(por_categoria[categoria])
        if lineas:
            grupos[categoria] = lineas
    return grupos


def _render(grupos: dict[str, list[str]]) -> str:
    bloques = [f"*{categoria[:1].upper()}{categoria[1:]}:*\n" + "\n".join(lineas) for categoria, lineas in grupos.items()]
    cuerpo = "\n\n".join(bloques)
    return f"{CLIENT_MARK}{cuerpo}\n\nMirá todo en la web: {_web_url()}\n{LISTADO_CLOSING}"


def build_listar_catalogo(fuente: FuenteCatalogo) -> Tool:
    def listar_catalogo(args: ListarCatalogoArgs) -> str:
        """Lista el catálogo con precio y colores con stock. Argumento categoria: solo si el cliente la nombró."""
        categoria = (args.categoria or "").strip() or None
        try:
            variantes = fuente.listar_variantes(categoria)
            if categoria is not None and not variantes:
                disponibles = _opciones(list(_agrupar(fuente.listar_variantes(None))))
                return (
                    f"No existe la categoria '{categoria}'. Categorias disponibles: {', '.join(disponibles)}. "
                    "Preguntale al cliente cual quiere ver."
                )
        except Exception:
            return LISTADO_DOWN_NOTICE
        grupos = _agrupar(variantes)
        if not grupos:
            return f"{CLIENT_MARK}Por ahora no tenemos stock en esa categoría. Mirá la web: {_web_url()}"
        return _render(grupos)

    return Tool("listar_catalogo", listar_catalogo.__doc__ or "", ListarCatalogoArgs, listar_catalogo)

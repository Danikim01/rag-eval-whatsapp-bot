from business.tenant import load_tenant
import pytest

from business.agent.prompt import build_system_prompt
from business.agent.tools_listado import (
    LISTADO_CLOSING,
    LISTADO_DOWN_NOTICE,
    ListarCatalogoArgs,
    build_listar_catalogo,
)
from business.agent.tools_stock import CLIENT_MARK, client_text
from business.catalogo.fuente import FuenteNoDisponible, Variante
from business.catalogo.sheet import _raiz_categoria, normalizar


def v(modelo, color, categoria, unidades=5, precio=12000, talle="M"):
    return Variante(
        modelo=modelo, color=color, talle=talle, unidades=unidades, precio=precio,
        categoria=categoria, descripcion="x", foto_url=None,
    )


class FakeFuente:
    def __init__(self, variantes):
        self.variantes = variantes

    def buscar_variantes(self, modelo, color=None, talle=None):
        return []

    def listar_variantes(self, categoria=None):
        if categoria is None:
            return list(self.variantes)
        raiz = _raiz_categoria(categoria)
        return [x for x in self.variantes if _raiz_categoria(x.categoria) == raiz]


class Caida:
    def buscar_variantes(self, modelo, color=None, talle=None):
        raise FuenteNoDisponible("down")

    def listar_variantes(self, categoria=None):
        raise FuenteNoDisponible("down")


CATALOGO = [
    v("Pollera tubo", "negro", "Polleras", precio=12000),
    v("Pollera tubo", "azul", "Polleras", precio=12000, talle="L"),
    v("Pollera tubo", "beige", "Polleras"),
    v("Pollera mini", "rojo", "Polleras", precio=9000),
    v("Blazer clasico", "negro", "Blazers", precio=30000),
    v("Campera pu", "marron", "Camperas", precio=40000),
]


def correr(fuente, **args):
    return build_listar_catalogo(fuente).run(args)


@pytest.fixture(autouse=True)
def sin_url(monkeypatch):
    monkeypatch.delenv("TENANT_WEB_URL", raising=False)


def test_ac1_listado_completo_agrupado_con_link_y_cierre():
    out = correr(FakeFuente(CATALOGO))
    texto = client_text(out)
    assert texto is not None
    assert "Pollera tubo - $12000 - azul, beige, negro" in texto
    assert "Pollera mini - $9000 - rojo" in texto
    assert "Blazer clasico - $30000 - negro" in texto
    assert "Campera pu - $40000 - marron" in texto
    assert texto.index("Blazers") < texto.index("Camperas") < texto.index("Polleras")
    assert load_tenant().web_url in texto
    assert texto.endswith(LISTADO_CLOSING)
    assert LISTADO_CLOSING == "Las fotos las mando por prenda: decime cuál querés ver."


@pytest.mark.parametrize("pedido", ["Polleras", "pollera", "POLLERAS"])
def test_ac2_categoria_tolerante(pedido):
    texto = client_text(correr(FakeFuente(CATALOGO), categoria=pedido))
    assert "Pollera tubo" in texto and "Pollera mini" in texto
    assert "Blazer" not in texto and "Campera" not in texto


def test_ac3_categoria_inexistente_devuelve_opciones_al_modelo():
    out = correr(FakeFuente(CATALOGO), categoria="zapatos")
    assert client_text(out) is None
    assert CLIENT_MARK not in out
    assert "zapatos" in out
    for categoria in ("Blazers", "Camperas", "Polleras"):
        assert categoria in out


def test_ac4_modelos_sin_stock_y_categorias_vacias_ocultos():
    catalogo = CATALOGO + [
        v("Pollera maxi", "negro", "Polleras", unidades=0),
        v("Pollera maxi", "azul", "Polleras", unidades=0),
        v("Short lino", "blanco", "Shorts", unidades=0),
        v("Pollera tubo", "verde", "Polleras", unidades=0),
    ]
    texto = client_text(correr(FakeFuente(catalogo)))
    assert "Pollera maxi" not in texto
    assert "Short" not in texto
    assert "verde" not in texto
    assert "Pollera tubo" in texto


def test_categoria_existente_sin_stock_no_se_confunde_con_inexistente():
    catalogo = [v("Short lino", "blanco", "Shorts", unidades=0), v("Blazer", "negro", "Blazers")]
    out = correr(FakeFuente(catalogo), categoria="shorts")
    assert client_text(out) is not None
    assert "Short lino" not in out


def test_ac5_sin_unidades_ni_talles_y_sin_marca_visible():
    catalogo = [v("Pollera tubo", "negro", "Polleras", unidades=77, talle="XL")]
    out = correr(FakeFuente(catalogo))
    texto = client_text(out)
    assert out.startswith(CLIENT_MARK)
    assert "[RESPUESTA_AL_CLIENTE]" not in texto
    assert "77" not in texto
    assert "XL" not in texto
    assert "unidades" not in normalizar(texto)


def test_precio_distinto_entre_variantes_usa_el_menor():
    catalogo = [
        v("Pollera tubo", "negro", "Polleras", precio=15000),
        v("Pollera tubo", "azul", "Polleras", precio=12000),
        v("Pollera tubo", "beige", "Polleras", precio=13000),
    ]
    texto = client_text(correr(FakeFuente(catalogo)))
    assert "Pollera tubo - $12000 - azul, beige, negro" in texto
    assert "15000" not in texto


def test_ac6_fuente_caida_avisa_al_cliente():
    out = correr(Caida())
    assert out == LISTADO_DOWN_NOTICE
    assert client_text(out) is not None
    assert "[RESPUESTA_AL_CLIENTE]" not in client_text(out)


def test_ac8_link_sale_de_env(monkeypatch):
    monkeypatch.setenv("TENANT_WEB_URL", "https://sistar.example/tienda")
    texto = client_text(correr(FakeFuente(CATALOGO)))
    assert "https://sistar.example/tienda" in texto
    assert load_tenant().web_url not in texto


def test_categoria_en_blanco_equivale_a_sin_categoria():
    texto = client_text(correr(FakeFuente(CATALOGO), categoria="  "))
    assert "Blazer clasico" in texto and "Pollera tubo" in texto


def test_args_validan_largo():
    out = build_listar_catalogo(FakeFuente(CATALOGO)).run({"categoria": "x" * 500})
    assert client_text(out) is None
    assert "categoria" in out
    assert ListarCatalogoArgs().categoria is None


def test_ac8_prompt_menciona_la_tool_solo_con_catalogo():
    con = build_system_prompt(None, with_stock=True)
    sin = build_system_prompt(None, with_stock=False)
    assert "listar_catalogo" in con
    assert "listar_catalogo" not in sin


def test_category_header_is_bold_capitalized_with_colon_and_newline():
    fuente = FakeFuente([v("Blazer clasico", "negro", "blazers", precio=30000)])
    texto = client_text(correr(fuente))
    assert "*Blazers:*\nBlazer clasico" in texto

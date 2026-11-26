import pytest

from business.agent.tools_pedido import build_armar_borrador
from business.agent.tools_stock import client_text
from business.tests.test_agent_stock import FakeFuente, variante
from wabot.orders import OrderStore

WA = "5491100000000"


@pytest.fixture
def orders(tmp_path):
    return OrderStore(str(tmp_path / "orders.db"))


def catalogo():
    return FakeFuente(
        [
            variante("Remera basica", "negro", "M", 14),
            variante("Remera basica", "negro", "L", 3),
            variante("Remera basica", "blanco", "M", 20),
            variante("Buzo canguro", "gris", "M", 10),
        ]
    )


def tool(orders, pregunta=""):
    return build_armar_borrador(catalogo(), orders, WA, pregunta)


def item(modelo="Remera basica", color="negro", talle="M", cantidad=6):
    return {"modelo": modelo, "color": color, "talle": talle, "cantidad": cantidad}


def test_arma_borrador_con_total_calculado_en_codigo(orders):
    out = client_text(tool(orders).run({"items": [item(cantidad=6), item("Buzo canguro", "gris", "M", 4)]}))
    pedido = orders.borrador_abierto(WA)
    assert pedido.total == 10000
    assert len(pedido.items) == 2
    assert "$10000" in out
    assert "Remera basica negro talle M: 6 x $1000 = $6000" in out
    assert "sí" in out.lower()


def test_la_salida_va_marcada_para_el_cliente(orders):
    assert client_text(tool(orders).run({"items": [item()]})) is not None


def test_un_item_sin_stock_no_crea_borrador(orders):
    out = client_text(tool(orders).run({"items": [item(), item("Remera basica", "negro", "L", 50)]}))
    assert orders.borrador_abierto(WA) is None
    assert "Remera basica negro L" in out
    assert "stock" in out.lower()


def test_modelo_inexistente_no_crea_borrador(orders):
    out = client_text(tool(orders).run({"items": [item("Campera polar")]}))
    assert orders.borrador_abierto(WA) is None
    assert "Campera polar" in out


def test_color_inexistente_ofrece_opciones(orders):
    out = client_text(tool(orders).run({"items": [item(color="rojo")]}))
    assert orders.borrador_abierto(WA) is None
    assert "negro" in out and "blanco" in out


def test_talle_inexistente_ofrece_opciones(orders):
    out = client_text(tool(orders).run({"items": [item(talle="XL")]}))
    assert orders.borrador_abierto(WA) is None
    assert "M" in out and "L" in out


def test_modelo_ambiguo_no_crea_borrador(orders):
    fuente = FakeFuente([variante("Remera basica", "negro", "M", 14), variante("Remera oversize", "negro", "M", 14)])
    t = build_armar_borrador(fuente, orders, WA, "quiero 6 remeras")
    out = client_text(t.run({"items": [item("Remera")]}))
    assert orders.borrador_abierto(WA) is None
    assert "Remera oversize" in out


def test_items_repetidos_se_suman_antes_de_validar_stock(orders):
    out = client_text(tool(orders).run({"items": [item(cantidad=10), item(cantidad=10)]}))
    assert orders.borrador_abierto(WA) is None
    assert "stock" in out.lower()


def test_cantidad_invalida_la_rechaza_el_esquema(orders):
    out = tool(orders).run({"items": [item(cantidad=0)]})
    assert orders.borrador_abierto(WA) is None
    assert "cantidad" in out


def test_sin_items_lo_rechaza_el_esquema(orders):
    tool(orders).run({"items": []})
    assert orders.borrador_abierto(WA) is None


def test_un_segundo_borrador_reemplaza_al_primero(orders):
    t = tool(orders)
    t.run({"items": [item(cantidad=6)]})
    primero = orders.borrador_abierto(WA)
    t.run({"items": [item(cantidad=8)]})
    segundo = orders.borrador_abierto(WA)
    assert segundo.reemplaza_a == primero.id
    assert segundo.total == 8000


def test_fuente_caida_no_crea_borrador(orders):
    from business.tests.test_agent_stock import CaidaFuente

    t = build_armar_borrador(CaidaFuente(), orders, WA)
    out = client_text(t.run({"items": [item()]}))
    assert orders.borrador_abierto(WA) is None
    assert "no puedo" in out.lower()


def test_la_tool_no_recibe_telefono():
    schema = build_armar_borrador(catalogo(), None, WA).spec()
    assert "wa_id" not in str(schema) and "telefono" not in str(schema)


def test_color_y_talle_opcionales_se_completan_con_unica_opcion(orders):
    out = client_text(tool(orders).run({"items": [{"modelo": "Buzo canguro", "cantidad": 4}]}))
    assert "borrador de tu pedido" in out
    assert orders.borrador_abierto(WA).items[0].color == "gris"


def test_sin_talle_ofrece_talles_con_stock(orders):
    out = client_text(tool(orders).run({"items": [{"modelo": "Remera basica", "color": "negro", "cantidad": 10}]}))
    assert "Falta el talle" in out and "M (14)" in out and "L (3)" not in out
    assert orders.borrador_abierto(WA) is None


def test_tela_en_color_se_ignora(orders):
    out = client_text(tool(orders).run({"items": [{"modelo": "Buzo canguro", "color": "canguro", "cantidad": 2}]}))
    assert "borrador de tu pedido" in out


def test_sin_color_con_varios_colores_los_lista(orders):
    out = client_text(tool(orders).run({"items": [{"modelo": "Remera basica", "talle": "M", "cantidad": 2}]}))
    assert "Falta el color" in out and "blanco" in out and "negro" in out


def test_stock_insuficiente_informa_cuanto_hay(orders):
    out = client_text(tool(orders).run({"items": [item(talle="L", cantidad=9)]}))
    assert "hay 3" in out


def test_linea_muestra_precio_unitario_y_subtotal(orders):
    out = client_text(tool(orders).run({"items": [{"modelo": "Buzo canguro", "cantidad": 4}]}))
    pedido = orders.borrador_abierto(WA)
    unit = pedido.items[0].precio
    assert f"4 x ${unit} = ${4 * unit}" in out
    assert f"Total: ${4 * unit}" in out


def catalogo_sistar():
    return FakeFuente(
        [
            variante("Pantalon chupin bengalina", "marino", "T1", 10),
            variante("Pantalon chupin bengalina", "marino", "T2", 10),
            variante("Pantalon chupin bengalina", "negro", "T2", 10),
            variante("Blazer clasico sastrero", "negro", "T1", 10),
            variante("Blazer clasico sastrero", "negro", "T2", 10),
        ]
    )


def tool_sistar(orders, pregunta=""):
    return build_armar_borrador(catalogo_sistar(), orders, WA, pregunta)


def test_modelo_con_color_talle_y_plural_dentro_del_nombre(orders):
    out = client_text(tool_sistar(orders).run({"items": [{"modelo": "pantalones chupin bengalina marino T2", "cantidad": 5}]}))
    assert "borrador de tu pedido" in out
    assert "Pantalon chupin bengalina marino talle 2: 5 x $1000" in out


@pytest.mark.parametrize("talle", ["1", "t1", "T1", "talle 1", "Talle T1"])
def test_talle_sin_prefijo_equivale_a_t_numero(orders, talle):
    out = client_text(tool_sistar(orders).run({"items": [{"modelo": "Blazer clasico sastrero", "color": "negro", "talle": talle, "cantidad": 3}]}))
    assert "borrador de tu pedido" in out
    assert "negro talle 1: 3 x" in out


def test_curva_arma_una_unidad_por_talle(orders):
    out = client_text(tool_sistar(orders).run({"items": [{"modelo": "Blazer clasico sastrero", "talle": "curva", "cantidad": 1}]}))
    assert "Blazer clasico sastrero negro, 1 por talle (T1, T2): $2000" in out
    assert "Total: $2000" in out


def test_n_curvas_multiplica_cada_talle(orders):
    out = client_text(tool_sistar(orders).run({"items": [{"modelo": "Blazer clasico sastrero", "talle": "curvas", "cantidad": 3}]}))
    assert "3 por talle (T1, T2): $6000" in out
    assert "Total: $6000" in out


def test_borrador_aclara_que_no_esta_cerrado_y_que_confirmar_lo_cierra(orders):
    out = client_text(tool_sistar(orders).run({"items": [{"modelo": "Blazer clasico sastrero", "color": "negro", "talle": "T1", "cantidad": 1}]})).lower()
    assert "borrador" in out
    assert "todavía no está cerrado" in out
    assert "cerrado definitivamente" in out


def test_rango_de_talles_consecutivos_se_resume():
    from business.agent.tools_pedido import rango_talles

    assert rango_talles(["T1", "T2", "T3", "T4", "T5", "T6"]) == "T1 a T6"
    assert rango_talles(["talle 1", "talle 3"]) == "T1, T3"


def test_nuevo_borrador_conserva_items_del_borrador_abierto(orders):
    tool(orders).run({"items": [item(cantidad=6)]})
    tool(orders).run({"items": [item("Buzo canguro", "gris", "M", 4)]})
    pedido = orders.borrador_abierto(WA)
    assert {(i.modelo, i.cantidad) for i in pedido.items} == {("Remera basica", 6), ("Buzo canguro", 4)}
    assert pedido.total == 10000


def test_reenviar_la_misma_variante_pisa_la_cantidad(orders):
    tool(orders).run({"items": [item(cantidad=6)]})
    out = client_text(tool(orders).run({"items": [item(cantidad=8)]}))
    pedido = orders.borrador_abierto(WA)
    assert [(i.modelo, i.cantidad) for i in pedido.items] == [("Remera basica", 8)]
    assert pedido.total == 8000
    assert "$8000" in out

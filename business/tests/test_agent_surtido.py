import pytest

from business.agent.surtido import repartir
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
            variante("Pollera tubo", "marino", "T2", 10),
            variante("Pollera tubo", "negro", "T2", 4),
            variante("Pollera tubo", "beige", "T2", 0),
            variante("Pollera mini", "negro", "T2", 5),
            variante("Buzo canguro", "gris", "M", 2),
            variante("Buzo canguro", "negro", "M", 0),
            variante("Remera basica", "blanco", "M", 20),
        ]
    )


def tool(orders, pregunta=""):
    return build_armar_borrador(catalogo(), orders, WA, pregunta)


def pedir(modelo="Pollera tubo", cantidad=6, talle="T2", **extra):
    return {"items": [{"modelo": modelo, "talle": talle, "cantidad": cantidad, "surtido": True, **extra}]}


def test_repartir_parejo():
    assert repartir(6, [10, 10]) == [3, 3]


def test_repartir_resto_al_de_mas_stock():
    assert repartir(7, [4, 10]) == [3, 4]


def test_repartir_respeta_tope_de_stock():
    assert repartir(8, [2, 10]) == [2, 6]


def test_repartir_nunca_pasa_del_total():
    assert repartir(20, [3, 4]) == [3, 4]


def test_repartir_ignora_sin_stock():
    assert repartir(4, [0, 5, 5]) == [0, 2, 2]


def test_surtido_reparte_parejo_y_crea_borrador(orders):
    out = client_text(tool(orders, "6 polleras tubo surtidas talle 2").run(pedir()))
    pedido = orders.borrador_abierto(WA)
    cantidades = {i.color: i.cantidad for i in pedido.items}
    assert cantidades == {"marino": 3, "negro": 3}
    assert "3 x" in out and "confirm" in out.lower()


def test_surtido_descarta_colores_sin_stock(orders):
    tool(orders, "6 polleras tubo surtidas talle 2").run(pedir())
    assert "beige" not in {i.color for i in orders.borrador_abierto(WA).items}


def test_surtido_no_pasa_el_stock_de_un_color(orders):
    tool(orders, "12 polleras tubo surtidas talle 2").run(pedir(cantidad=12))
    cantidades = {i.color: i.cantidad for i in orders.borrador_abierto(WA).items}
    assert cantidades == {"marino": 8, "negro": 4}


def test_surtido_mezcla_modelos(orders):
    tool(orders, "6 polleras surtidas talle 2").run(pedir(modelo="pollera"))
    pedido = orders.borrador_abierto(WA)
    assert {i.modelo for i in pedido.items} == {"Pollera tubo", "Pollera mini"}
    assert sum(i.cantidad for i in pedido.items) == 6
    assert max(i.cantidad for i in pedido.items) - min(i.cantidad for i in pedido.items) <= 1


def test_stock_total_menor_avisa_y_no_arma(orders):
    out = client_text(tool(orders, "30 polleras tubo surtidas talle 2").run(pedir(cantidad=30)))
    assert orders.borrador_abierto(WA) is None
    assert "14" in out and "querés que lo arme" in out.lower()
    assert "cliente" not in out.lower() and "ajustarlo" not in out.lower()


def test_stock_menor_con_aceptar_menos_arma_lo_que_hay(orders):
    tool(orders, "30 polleras tubo surtidas talle 2").run(pedir(cantidad=30, aceptar_menos=True))
    assert sum(i.cantidad for i in orders.borrador_abierto(WA).items) == 14


def test_un_solo_color_con_stock_lo_dice(orders):
    out = client_text(tool(orders, "2 buzos canguro surtidos talle m").run(pedir("Buzo canguro", 2, "M")))
    assert "solo viene en" in out.lower() and "gris" in out.lower()
    assert orders.borrador_abierto(WA).items[0].cantidad == 2


def test_sin_stock_no_arma(orders):
    out = client_text(tool(orders, "surtido").run(pedir("Buzo canguro", 2, "XL")))
    assert orders.borrador_abierto(WA) is None
    assert out


def multitalle():
    return FakeFuente(
        [
            variante("Pollera tubo", "marino", "T1", 10),
            variante("Pollera tubo", "marino", "T2", 10),
            variante("Pollera tubo", "negro", "T1", 4),
            variante("Pollera tubo", "negro", "T2", 4),
        ]
    )


def sin_talle(cantidad=6):
    return {"items": [{"modelo": "Pollera tubo", "cantidad": cantidad, "surtido": True}]}


def test_talle_dicho_en_la_pregunta_si_el_modelo_lo_omite(orders):
    t = build_armar_borrador(multitalle(), orders, WA, "6 polleras tubo surtidas talle 2")
    out = client_text(t.run(sin_talle()))
    assert "falta el talle" not in out.lower()
    pedido = orders.borrador_abierto(WA)
    assert {i.talle for i in pedido.items} == {"T2"}
    assert sum(i.cantidad for i in pedido.items) == 6


def test_talle_en_la_pregunta_activa_aviso_de_faltante(orders):
    t = build_armar_borrador(multitalle(), orders, WA, "50 polleras tubo surtidas talle 2")
    out = client_text(t.run(sin_talle(50)))
    assert "14" in out and "querés que lo arme" in out.lower()


def test_sin_talle_en_la_pregunta_sigue_pidiendolo(orders):
    t = build_armar_borrador(multitalle(), orders, WA, "6 polleras tubo surtidas")
    assert "falta el talle" in client_text(t.run(sin_talle())).lower()
    assert orders.borrador_abierto(WA) is None


def test_talles_ambiguos_en_la_pregunta_no_se_infieren(orders):
    t = build_armar_borrador(multitalle(), orders, WA, "6 polleras tubo talle 1 y talle 2")
    assert "falta el talle" in client_text(t.run(sin_talle())).lower()


def variantes_uno():
    return FakeFuente(
        [
            variante("Pollera tubo", "marino", "T1", 10),
            variante("Pollera tubo", "marino", "T2", 10),
            variante("Pollera tubo", "negro", "T1", 4),
            variante("Pollera tubo", "negro", "T2", 0),
            variante("Pollera tubo", "beige", "T1", 3),
        ]
    )


def uno(color=None, modelo="Pollera tubo"):
    item = {"modelo": modelo, "cantidad": 1, "uno_por_variante": True}
    if color:
        item["color"] = color
    return {"items": [item]}


def test_uno_por_variante_arma_una_unidad_de_cada_talle_y_color_con_stock(orders):
    t = build_armar_borrador(variantes_uno(), orders, WA, "separame uno por talle y color")
    out = client_text(t.run(uno()))
    pedido = orders.borrador_abierto(WA)
    assert {(i.color, i.talle, i.cantidad) for i in pedido.items} == {
        ("marino", "T1", 1), ("marino", "T2", 1), ("negro", "T1", 1), ("beige", "T1", 1),
    }
    assert "confirm" in out.lower()


def test_uno_por_variante_filtra_por_color_si_el_cliente_lo_dijo(orders):
    t = build_armar_borrador(variantes_uno(), orders, WA, "uno por talle en marino")
    t.run(uno("marino"))
    assert {(i.color, i.talle) for i in orders.borrador_abierto(WA).items} == {("marino", "T1"), ("marino", "T2")}


def test_uno_por_variante_sin_stock_no_arma(orders):
    t = build_armar_borrador(variantes_uno(), orders, WA, "uno por talle")
    out = client_text(t.run(uno("rojo")))
    assert orders.borrador_abierto(WA) is None
    assert out


def test_uno_por_variante_con_demasiadas_variantes_avisa(orders):
    muchas = FakeFuente([variante("Remera", f"color{i}", "M", 5) for i in range(15)])
    t = build_armar_borrador(muchas, orders, WA, "uno por talle y color")
    out = client_text(t.run(uno(modelo="Remera")))
    assert orders.borrador_abierto(WA) is None
    assert "15" in out

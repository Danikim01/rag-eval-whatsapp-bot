import pytest

from business.agent.provider import AssistantMessage, ToolCall
from business.bot import HISTORY_TURNS
from business.bot import reply as reply_completo
from business.estado import EstadoCollector, EstadoConversacion
from business.tests.test_agent_stock import FakeFuente, variante
from business.tests.test_bot_pedido import OWNER, WA, FakeRetriever, ScriptedProvider, generate
from wabot.orders import OrderStore, PedidoItem
from wabot.store import MessageStore

BLOQUE = "estado actual de la conversación"


@pytest.fixture
def orders(tmp_path):
    return OrderStore(str(tmp_path / "orders.db"))


@pytest.fixture
def estados(tmp_path):
    return MessageStore(str(tmp_path / "s.db"))


def catalogo():
    return FakeFuente([variante("Remera", "Negro", "M", 10), variante("Remera", "Negro", "L", 10)])


def llamada(nombre, **args):
    return AssistantMessage(text="", tool_calls=[ToolCall(id="1", name=nombre, arguments=args)])


def turno(texto, orders, estados, script, history=None, wa=WA):
    provider = ScriptedProvider(script)
    reply_completo(
        texto, history or [], OWNER, FakeRetriever(), generate,
        provider=provider, catalogo=catalogo(), conversation_id=wa,
        handoff_store={}, orders=orders, estados=estados,
    )
    return provider


def prompt_de(provider, i=0):
    return provider.calls[i][0][0]["content"]


ARMAR = {"items": [{"modelo": "Remera", "color": "Negro", "talle": "M", "cantidad": 6}]}


def test_armar_borrador_exitoso_guarda_estado(orders, estados):
    turno("quiero 6 remeras negras M", orders, estados, [llamada("armar_borrador_pedido", **ARMAR), AssistantMessage(text="ok")])
    estado = estados.get(WA)
    assert estado.modelo == "Remera"
    assert estado.colores == ["Negro"]
    assert estado.talles == ["M"]
    assert estado.cantidad == 6


def test_consultar_stock_guarda_estado(orders, estados):
    turno(
        "hay remera negra M?", orders, estados,
        [llamada("consultar_stock", modelo="Remera", color="Negro", talle="M", cantidad=4), AssistantMessage(text="ok")],
    )
    estado = estados.get(WA)
    assert estado.modelo == "Remera"
    assert estado.cantidad == 4
    assert estado.talles == ["M"]


def test_tool_fallida_no_guarda_estado(orders, estados):
    turno(
        "hay camperas?", orders, estados,
        [llamada("consultar_stock", modelo="Campera", cantidad=4), AssistantMessage(text="ok")],
    )
    assert estados.get(WA) is None


def test_estado_vigente_se_inyecta_en_el_prompt(orders, estados):
    estados.save(WA, EstadoConversacion(modelo="Remera", cantidad=6))
    provider = turno("y en blanco?", orders, estados, [AssistantMessage(text="ok")])
    assert BLOQUE in prompt_de(provider).lower()
    assert "Remera" in prompt_de(provider)


def test_sin_estado_no_hay_bloque(orders, estados):
    provider = turno("precio del envio", orders, estados, [AssistantMessage(text="ok")])
    assert BLOQUE not in prompt_de(provider).lower()


def test_estado_no_se_filtra_a_otro_cliente(orders, estados):
    estados.save(WA, EstadoConversacion(modelo="Remera", cantidad=6))
    provider = turno("precio del envio", orders, estados, [AssistantMessage(text="ok")], wa="5491199999999")
    assert BLOQUE not in prompt_de(provider).lower()


def test_estado_sobrevive_mas_de_doce_turnos(orders, estados):
    turno("quiero 6 remeras negras M", orders, estados, [llamada("armar_borrador_pedido", **ARMAR), AssistantMessage(text="ok")])
    historia = [("user" if i % 2 == 0 else "assistant", f"charla {i}") for i in range(HISTORY_TURNS * 2)]
    provider = turno("dale seguimos", orders, estados, [AssistantMessage(text="ok")], history=historia)
    prompt = prompt_de(provider)
    assert "Remera" in prompt
    assert "Cantidad: 6" in prompt
    assert not any("quiero 6 remeras" in m["content"] for m in provider.calls[0][0][1:] if isinstance(m["content"], str))


def test_cambio_de_modelo_descarta_datos_del_anterior(estados):
    previo = EstadoConversacion(modelo="Remera", colores=["Negro"], talles=["M"], cantidad=6)
    colector = EstadoCollector()
    colector.reportar(modelo="Pantalon", color="Azul")
    nuevo = colector.aplicar(previo)
    assert nuevo.modelo == "Pantalon"
    assert nuevo.colores == ["Azul"]
    assert nuevo.talles == []
    assert nuevo.cantidad is None


def test_mismo_modelo_acumula_colores_y_talles():
    previo = EstadoConversacion(modelo="Remera", colores=["Negro"], talles=["M"], cantidad=6)
    colector = EstadoCollector()
    colector.reportar(modelo="remera", color="Blanco", talle="L")
    nuevo = colector.aplicar(previo)
    assert nuevo.colores == ["Negro", "Blanco"]
    assert nuevo.talles == ["M", "L"]
    assert nuevo.cantidad == 6


def test_colector_vacio_no_cambia_nada():
    previo = EstadoConversacion(modelo="Remera")
    assert EstadoCollector().aplicar(previo) is previo
    assert EstadoCollector().aplicar(None) is None


def test_modo_viene_del_pedido(orders, estados):
    args = {"items": [{"modelo": "Remera", "color": "Negro", "talle": "M", "cantidad": 6, "uno_por_variante": True}]}
    turno("una de cada", orders, estados, [llamada("armar_borrador_pedido", **args), AssistantMessage(text="ok")])
    assert estados.get(WA).modo == "uno_por_variante"


@pytest.mark.parametrize("texto", ["sí", "no"])
def test_cerrar_borrador_borra_estado(orders, estados, texto):
    orders.crear_borrador(WA, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    estados.save(WA, EstadoConversacion(modelo="Remera", cantidad=6))
    turno(texto, orders, estados, [])
    assert estados.get(WA) is None


def test_cerrar_borrador_de_otro_no_borra_estado_ajeno(orders, estados):
    orders.crear_borrador(WA, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    estados.save("otro", EstadoConversacion(modelo="Urban"))
    turno("sí", orders, estados, [])
    assert estados.get("otro") is not None


def test_ninguna_tool_escribe_estado_para_el_modelo(orders, estados):
    provider = turno("precio del envio", orders, estados, [AssistantMessage(text="ok")])
    nombres = provider.calls[0][1]
    assert not any("estado" in n for n in nombres)


def test_sin_estados_el_bot_sigue_funcionando(orders):
    provider = ScriptedProvider([llamada("armar_borrador_pedido", **ARMAR), AssistantMessage(text="ok")])
    reply_completo(
        "quiero 6", [], OWNER, FakeRetriever(), generate,
        provider=provider, catalogo=catalogo(), conversation_id=WA, handoff_store={}, orders=orders,
    )

import re

from business.tono import EMOJI_PATTERN
import pytest

from business.agent.provider import AssistantMessage, ToolCall
from business.bot import reply as reply_completo
from business.tests.test_agent_stock import FakeFuente, variante
from wabot.orders import OrderStore, PedidoItem

OWNER = "5491112345678"
WA = "5491100000000"


class FakeRetriever:
    def retrieve(self, question, k=4):
        return []


class ScriptedProvider:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools):
        self.calls.append((list(messages), [t.get("name") for t in tools]))
        return self.script.pop(0)


def generate(prompt):
    return "answer"


def explode(prompt):
    raise AssertionError("no debe llamar al modelo")


@pytest.fixture
def orders(tmp_path):
    return OrderStore(str(tmp_path / "orders.db"))


@pytest.fixture
def borrador(orders):
    items = [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)]
    return orders.crear_borrador(WA, items, 6000)


def sin_emoji(texto):
    return re.sub(r" ?" + EMOJI_PATTERN.pattern, "", texto).rstrip()


def responder(texto, orders, provider=None, gen=generate, catalogo=None):
    return sin_emoji(reply_completo(
        texto, [], OWNER, FakeRetriever(), gen,
        provider=provider or ScriptedProvider([]), catalogo=catalogo or FakeFuente([]),
        conversation_id=WA, orders=orders,
    ).texto)


@pytest.mark.parametrize("texto", ["sí", "Si", "si!", "dale", "Confirmo", "ok", "Sí, confirmo", "si, confirmar", "Sí, confirmar!", "dale, confirmar", "si confirmado"])
def test_si_explicito_confirma_el_borrador(orders, borrador, texto):
    out = responder(texto, orders, gen=explode)
    assert orders.get(borrador.id).estado == "pendiente"
    assert "aprobaci" in out.lower()


@pytest.mark.parametrize("texto", ["no", "No", "no gracias", "cancelar", "mejor no"])
def test_no_explicito_cancela_sin_avisar(orders, borrador, texto):
    out = responder(texto, orders, gen=explode)
    assert orders.get(borrador.id).estado == "cancelado"
    assert "cancel" in out.lower()


def test_si_sin_borrador_va_al_agente(orders):
    provider = ScriptedProvider([AssistantMessage(text="respuesta agente")])
    out = responder("sí", orders, provider=provider)
    assert out == "respuesta agente"
    assert len(provider.calls) == 1


def test_texto_ambiguo_con_borrador_va_al_agente(orders, borrador):
    provider = ScriptedProvider([AssistantMessage(text="respuesta agente")])
    out = responder("sí pero agregá una remera blanca", orders, provider=provider)
    assert out == "respuesta agente"
    assert orders.get(borrador.id).estado == "borrador"


def test_confirmar_dos_veces_no_duplica(orders, borrador):
    responder("sí", orders, gen=explode)
    out = responder("sí", orders, provider=ScriptedProvider([AssistantMessage(text="agente")]))
    assert out == "agente"
    assert orders.get(borrador.id).estado == "pendiente"


def test_el_borrador_de_otro_cliente_no_se_confirma(orders, borrador):
    reply_completo(
        "sí", [], OWNER, FakeRetriever(), generate,
        provider=ScriptedProvider([AssistantMessage(text="agente")]), catalogo=FakeFuente([]),
        conversation_id="otro", orders=orders,
    )
    assert orders.get(borrador.id).estado == "borrador"


def test_agente_recibe_la_tool_de_pedidos_solo_con_store(orders):
    con = ScriptedProvider([AssistantMessage(text="ok")])
    responder("hola, quiero comprar", orders, provider=con)
    assert "armar_borrador_pedido" in con.calls[0][1]
    sin = ScriptedProvider([AssistantMessage(text="ok")])
    reply_completo(
        "hola, quiero comprar", [], OWNER, FakeRetriever(), generate,
        provider=sin, catalogo=FakeFuente([]), conversation_id=WA,
    )
    assert "armar_borrador_pedido" not in sin.calls[0][1]


def test_armar_borrador_por_el_agente_termina_con_resumen_marcado(orders):
    catalogo = FakeFuente([variante("Remera", "Negro", "M", 10)])
    call = AssistantMessage(
        text="",
        tool_calls=[ToolCall(
            id="1", name="armar_borrador_pedido",
            arguments={"items": [{"modelo": "Remera", "color": "Negro", "talle": "M", "cantidad": 6}]},
        )],
    )
    out = responder("quiero 6 remeras negras M", orders, provider=ScriptedProvider([call, AssistantMessage(text="ok")]), catalogo=catalogo)
    assert "Total: $6000" in out
    assert "[RESPUESTA_AL_CLIENTE]" not in out
    assert orders.borrador_abierto(WA) is not None


@pytest.mark.parametrize("texto", [
    "Me separás 3 pantalones chupin",
    "reservame 2 blazers",
    "apartame una campera",
    "lo retiro mañana",
    "Sepárame una campera",
])
def test_separar_reservar_apartar_retirar_redirigen_sin_store_de_pedidos(texto):
    out = reply_completo(
        texto, [], OWNER, FakeRetriever(), explode,
        provider=ScriptedProvider([]), catalogo=FakeFuente([]),
        conversation_id=WA,
    ).texto
    assert OWNER in out and "modelos u horarios" in out


@pytest.mark.parametrize("texto", [
    "Separame uno por talle y color",
    "Sepárame 3 pantalones chupin",
    "Me separás 3 pantalones chupin",
    "reservame 2 blazers",
])
def test_separar_con_store_de_pedidos_va_al_agente(orders, texto):
    provider = ScriptedProvider([AssistantMessage(text="respuesta agente")])
    out = responder(texto, orders, provider=provider)
    assert out == "respuesta agente"
    assert len(provider.calls) == 1


@pytest.mark.parametrize("texto", ["quiero comprar 6 remeras", "quiero hacer un pedido", "necesito 12 buzos"])
def test_compras_normales_no_redirigen(orders, texto):
    provider = ScriptedProvider([AssistantMessage(text="respuesta agente")])
    out = responder(texto, orders, provider=provider)
    assert out == "respuesta agente"


@pytest.mark.parametrize("texto", [
    "Armé tu pedido:\n- Pantalón chupin Marino T2: 7 x $96000\nTotal: $96000\n¿Lo confirmás?",
    "Tu pedido: 7 unidades. Total: $96000",
])
def test_borrador_inventado_sin_tool_no_llega_al_cliente(orders, texto):
    provider = ScriptedProvider([AssistantMessage(text=texto), AssistantMessage(text=texto)])
    out = responder("quiero 7 pantalones chupin marino T2", orders, provider=provider)
    assert "$96000" not in out
    assert "Armé tu pedido" not in out
    assert orders.borrador_abierto(WA) is None


def test_borrador_inventado_reintenta_y_arma_el_borrador_real(orders):
    catalogo = FakeFuente([variante("Remera", "Negro", "M", 10)])
    provider = ScriptedProvider([
        AssistantMessage(text="Armé tu pedido:\nTotal: $6000"),
        AssistantMessage(text="", tool_calls=[ToolCall(
            id="1", name="armar_borrador_pedido",
            arguments={"items": [{"modelo": "Remera", "color": "Negro", "talle": "M", "cantidad": 6}]},
        )]),
        AssistantMessage(text="listo"),
    ])
    out = responder("quiero 6 remeras negro M", orders, provider=provider, catalogo=catalogo)
    assert "Remera" in out
    assert orders.borrador_abierto(WA) is not None
    assert len(provider.calls) == 3
    assert "inventado" in provider.calls[1][0][-1]["content"]


@pytest.mark.parametrize("texto", [
    "de la pollera mini bengalina, separame uno por talle y color",
    "reservame 3 remeras",
    "apartame una campera",
])
def test_frase_de_compra_con_triage_handoff_llega_al_agente(orders, texto):
    provider = ScriptedProvider([AssistantMessage(text="respuesta agente")])
    out = responder(texto, orders, provider=provider, gen=lambda prompt: "handoff")
    assert out == "respuesta agente"
    assert len(provider.calls) == 1


def test_handoff_real_sigue_derivando_con_pedidos_activos(orders):
    provider = ScriptedProvider([])
    out = responder("quiero hablar con una persona", orders, provider=provider, gen=lambda prompt: "handoff")
    assert "wa.me" in out
    assert provider.calls == []


def test_confirmado_aclara_cierre_definitivo():
    from business.bot import PEDIDO_CONFIRMADO

    assert "cerrado definitivamente" in PEDIDO_CONFIRMADO
    assert "pedido nuevo" in PEDIDO_CONFIRMADO


@pytest.mark.parametrize("claim", [
    "Tu pedido no fue enviado todavía, ¿lo confirmamos?",
    "Todavía no se envió tu pedido.",
    "El pedido no llegó al equipo.",
    "Disculpá, no te puedo confirmar el envío porque el pedido aún no está en proceso.",
    "Tu pedido todavía no está confirmado.",
])
def test_falso_no_enviado_tras_confirmar_se_corrige(orders, borrador, claim):
    orders.confirmar(borrador.id)
    out = responder("gracias", orders, provider=ScriptedProvider([AssistantMessage(text=claim)]))
    assert f"N° {borrador.id}" in out
    assert "confirmado" in out and "no fue enviado" not in out


def test_no_enviado_con_borrador_abierto_no_se_toca(orders, borrador):
    claim = "Tu pedido no fue enviado todavía, ¿lo confirmamos?"
    out = responder("y mi pedido?", orders, provider=ScriptedProvider([AssistantMessage(text=claim)]))
    assert out == claim


@pytest.mark.parametrize("texto", [
    "No tenemos stock de ese modelo, pero podemos armar un pedido nuevo.",
    "Los pedidos no se pueden modificar una vez confirmados.",
])
def test_respuestas_normales_tras_confirmar_no_se_pisan(orders, borrador, texto):
    orders.confirmar(borrador.id)
    out = responder("consulta", orders, provider=ScriptedProvider([AssistantMessage(text=texto)]))
    assert out == texto

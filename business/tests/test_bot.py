import re

from business.tono import EMOJI_PATTERN
from business.bot import reply as reply_completo
from business.rag import build_prompt
from business.triage import CLARIFY_MARKER

OWNER = "5491112345678"


def sin_emoji(texto):
    return re.sub(r" ?" + EMOJI_PATTERN.pattern, "", texto).rstrip()


def reply(*args, **kwargs):
    return sin_emoji(reply_completo(*args, **kwargs).texto)


class FakeRetriever:
    def retrieve(self, question, k=4):
        return []


def make_generate(label, answer_text="respuesta rag"):
    def generate(prompt):
        if "Clasificá el último mensaje" in prompt:
            return label
        return answer_text

    return generate


def test_answer_goes_through_rag():
    out = reply("cuanto sale el buzo?", [], OWNER, FakeRetriever(), make_generate("answer"))
    assert out == "respuesta rag"


def test_clarify_returns_clarify_message_without_rag():
    out = reply("color de naranja?", [], OWNER, FakeRetriever(), make_generate("clarify"))
    assert CLARIFY_MARKER in out


def test_handoff_returns_owner_link_with_question():
    out = reply("hacen bordado?", [], OWNER, FakeRetriever(), make_generate("handoff"))
    assert f"https://wa.me/{OWNER}?text=" in out
    assert "bordado" in out


def test_second_clarify_becomes_handoff():
    history = [("user", "naranja?"), ("assistant", f"Perdón, {CLARIFY_MARKER}.")]
    out = reply("insisto", history, OWNER, FakeRetriever(), make_generate("clarify"))
    assert "wa.me" in out


def test_rag_prompt_includes_history_and_greeting_rule():
    prompt = build_prompt("y el envio?", [], history=[("user", "hola"), ("assistant", "buenas")])
    assert "Cliente: hola" in prompt and "Asistente: buenas" in prompt
    assert "saluda" in prompt.lower()


from business.agent.prompt import build_system_prompt
from business.agent.provider import AssistantMessage, ToolCall
from urllib.parse import quote

from business.agent.tools_catalog import HANDOFF_REPEAT_NOTICE
from business.scoring import HANDOFF_MARKER

class ScriptedProvider:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools):
        self.calls.append((list(messages), [t["name"] if "name" in t else t for t in tools]))
        return self.script.pop(0)


def call(name, call_id=None, **arguments):
    return AssistantMessage(text="", tool_calls=[ToolCall(id=call_id or f"c-{name}", name=name, arguments=arguments)])


def test_answer_branch_runs_tool_loop():
    provider = ScriptedProvider([call("buscar_info", consulta="horarios"), AssistantMessage(text="Abrimos de 9 a 18")])
    out = reply(
        "a que hora abren?", [], OWNER, FakeRetriever(), make_generate("answer"),
        provider=provider, conversation_id="c1",
    )
    assert out == "Abrimos de 9 a 18"
    assert len(provider.calls) == 2


def test_clarify_and_handoff_never_enter_the_loop():
    for label in ("clarify", "handoff"):
        provider = ScriptedProvider([])
        out = reply("x", [], OWNER, FakeRetriever(), make_generate(label), provider=provider, conversation_id="c1")
        assert provider.calls == []
        assert out


def test_handoff_signal_returns_owner_link():
    provider = ScriptedProvider([call("derivar_a_humano", motivo="quiere confirmar pedido"), AssistantMessage(text="ok")])
    out = reply(
        "confirmame el pedido", [], OWNER, FakeRetriever(), make_generate("answer"),
        provider=provider, conversation_id="c2",
    )
    assert f"https://wa.me/{OWNER}?text=" in out
    assert quote("confirmame el pedido") in out


def test_repeat_handoff_does_not_resend_link():
    first = ScriptedProvider([call("derivar_a_humano", motivo="m"), AssistantMessage(text="ok")])
    reply("confirmar", [], OWNER, FakeRetriever(), make_generate("answer"), provider=first, conversation_id="c3", ya_derivo=lambda: False)
    second = ScriptedProvider([call("derivar_a_humano", motivo="m"), AssistantMessage(text="Ya tiene tu consulta una persona del equipo")])
    out = reply("confirmar ya", [], OWNER, FakeRetriever(), make_generate("answer"), provider=second, conversation_id="c3", ya_derivo=lambda: True)
    assert "wa.me" not in out
    assert out == "Ya tiene tu consulta una persona del equipo"
    assert any(HANDOFF_REPEAT_NOTICE in m.get("content", "") for m in second.calls[1][0])


def test_history_and_question_reach_provider():
    provider = ScriptedProvider([AssistantMessage(text="hola")])
    reply(
        "y el envio?", [("user", "hola"), ("assistant", "buenas")], OWNER, FakeRetriever(), make_generate("answer"),
        provider=provider, conversation_id="c4",
    )
    messages = provider.calls[0][0]
    assert messages[0]["role"] == "system"
    assert [m["role"] for m in messages[1:]] == ["user", "assistant", "user"]
    assert messages[-1]["content"] == "y el envio?"


def test_system_prompt_forbids_confirming_orders():
    prompt = build_system_prompt("2026-11-18")
    assert "2026-11-18" in prompt
    assert HANDOFF_MARKER in prompt
    assert "confirm" in prompt.lower()
    assert "derivar_a_humano" in prompt


def test_consultar_stock_available_only_with_catalogo():
    class Vacio:
        def buscar_variantes(self, modelo, color=None, talle=None):
            return []

    with_cat = ScriptedProvider([AssistantMessage(text="a")])
    reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
          provider=with_cat, conversation_id="c8", catalogo=Vacio())
    without = ScriptedProvider([AssistantMessage(text="a")])
    reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
          provider=without, conversation_id="c9")
    assert "consultar_stock" in with_cat.calls[0][1]
    assert "consultar_stock" not in without.calls[0][1]
    assert "Nunca asumas 1" in with_cat.calls[0][0][0]["content"]
    assert "consultar_stock" not in without.calls[0][0][0]["content"]


def test_empty_model_text_falls_back_to_retry_message():
    from business.bot import EMPTY_REPLY_FALLBACK

    provider = ScriptedProvider([AssistantMessage(text="   ")])
    out = reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="c10")
    assert out == EMPTY_REPLY_FALLBACK


def _variante(modelo, color="", talle="", unidades=10):
    from business.catalogo.fuente import Variante

    return Variante(modelo=modelo, color=color, talle=talle, unidades=unidades, precio=100, categoria="c", descripcion="d")


class FakeCatalogo:
    def __init__(self, variantes):
        self.variantes = variantes

    def buscar_variantes(self, modelo, color=None, talle=None):
        return self.variantes


class BrokenCatalogo:
    def buscar_variantes(self, modelo, color=None, talle=None):
        raise RuntimeError("sheet down")


def test_stock_tool_text_is_returned_verbatim_over_model_text():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M"), _variante("Remera", "Azul", "M")])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera"),
        AssistantMessage(text="Hay stock, ¿querés que te derive con una persona?"),
    ])
    out = reply("tenes remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s1", catalogo=cat)
    assert "derive" not in out
    assert "color" in out
    assert "[RESPUESTA_AL_CLIENTE]" not in out


def test_stock_verdict_never_offers_handoff():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M", unidades=50)])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=10),
        AssistantMessage(text="Hay. Si querés te derivo con una persona"),
    ])
    out = reply("tenes 10 remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s2", catalogo=cat)
    assert out == "Sí, hay stock para 10 unidades de Remera."


def test_stock_down_is_returned_to_client():
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=3),
        AssistantMessage(text=""),
    ])
    out = reply("tenes 3 remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s3", catalogo=BrokenCatalogo())
    assert "no puedo consultar el stock" in out.lower()


def test_last_stock_result_wins():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M", unidades=50)])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera"),
        call("consultar_stock", modelo="remera", cantidad=5),
        AssistantMessage(text="listo"),
    ])
    out = reply("5 remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s4", catalogo=cat)
    assert out == "Sí, hay stock para 5 unidades de Remera."


def test_question_reaches_stock_tool_for_model_disambiguation():
    cat = FakeCatalogo([_variante("Remera Lisa"), _variante("Remera Estampada")])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=2),
        AssistantMessage(text="x"),
    ])
    out = reply("tenes 2 remera lisa?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s5", catalogo=cat)
    assert out == "Sí, hay stock para 2 unidades de Remera Lisa."


def test_handoff_takes_precedence_over_stock_text():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M", unidades=50)])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=2),
        call("derivar_a_humano", motivo="m"),
        AssistantMessage(text="ok"),
    ])
    out = reply("quiero 2 remeras", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s6", catalogo=cat)
    assert "wa.me" in out


def test_plural_question_disambiguates_model():
    cat = FakeCatalogo([_variante("Remera Lisa"), _variante("Remera Estampada")])
    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=2),
        AssistantMessage(text="x"),
    ])
    out = reply("necesito 2 remeras lisas, hay?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s7", catalogo=cat)
    assert out == "Sí, hay stock para 2 unidades de Remera Lisa."


def test_stock_question_without_tool_call_asks_for_everything():
    from business.agent.tools_stock import STOCK_ASK_ALL

    cat = FakeCatalogo([_variante("Remera", "Rojo", "M")])
    provider = ScriptedProvider([
        AssistantMessage(text="Sí, tenemos remera. ¿Querés el precio?"),
        AssistantMessage(text="Sí, tenemos remera."),
    ])
    out = reply("tenes remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s8", catalogo=cat)
    assert out == STOCK_ASK_ALL


def test_stock_question_without_tool_call_retries_and_uses_the_tool():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M", unidades=5)])
    provider = ScriptedProvider([
        AssistantMessage(text="Sí, tenemos."),
        call("consultar_stock", modelo="remera", color="rojo", talle="M", cantidad=2),
        AssistantMessage(text="x"),
    ])
    out = reply("tenes remera roja talle M y pantalon negro talle 4?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s8b", catalogo=cat)
    assert "Remera" in out
    assert "necesito que me digas" not in out


def test_non_stock_question_keeps_model_text_with_catalogo():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M")])
    provider = ScriptedProvider([AssistantMessage(text="Abrimos de 9 a 18")])
    out = reply("a que hora abren?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s9", catalogo=cat)
    assert out == "Abrimos de 9 a 18"


def test_stock_question_without_tool_call_but_with_handoff_keeps_handoff():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "M")])
    provider = ScriptedProvider([call("derivar_a_humano", motivo="m"), AssistantMessage(text="ok")])
    out = reply("tenes remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s10", catalogo=cat)
    assert "wa.me" in out


def test_stock_down_wins_over_model_handoff():
    from business.agent.tools_stock import STOCK_DOWN_NOTICE, client_text

    provider = ScriptedProvider([
        call("consultar_stock", modelo="remera", cantidad=3),
        call("derivar_a_humano", motivo="m"),
        AssistantMessage(text="ok"),
    ])
    out = reply("tenes 3 remeras?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s11", catalogo=BrokenCatalogo())
    assert out == client_text(STOCK_DOWN_NOTICE)


def _variante_foto(modelo, color, unidades=10, foto="https://example.com/f.jpg"):
    from business.catalogo.fuente import Variante

    return Variante(modelo_id=modelo.lower(), modelo=modelo, color=color, talle="M", unidades=unidades, precio=12000, categoria="c", descripcion="d", foto_url=foto)


class _HojaFotos:
    def fotos_de(self, modelo_id, color):
        if modelo_id == "remera" and color and color.lower() == "rojo":
            return ["https://example.com/f.jpg"], False
        return [], False


def _reply_raw(provider, cat, conv):
    from business.bot import reply as reply_raw

    return reply_raw("fotos de la remera roja", [], OWNER, FakeRetriever(), make_generate("answer"),
                     provider=provider, conversation_id=conv, catalogo=cat, fotos=_HojaFotos())


def test_mostrar_producto_available_only_with_catalogo_and_prompt_directive():
    cat = FakeCatalogo([])
    with_cat = ScriptedProvider([AssistantMessage(text="a")])
    _reply_raw(with_cat, cat, "p1")
    without = ScriptedProvider([AssistantMessage(text="a")])
    reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
          provider=without, conversation_id="p2")
    assert "mostrar_producto" in with_cat.calls[0][1]
    assert "mostrar_producto" not in without.calls[0][1]
    assert "mostrar_producto" in with_cat.calls[0][0][0]["content"]
    assert "mostrar_producto" not in without.calls[0][0][0]["content"]


def test_fotos_llegan_en_la_respuesta():
    cat = FakeCatalogo([_variante_foto("Remera", "Rojo")])
    provider = ScriptedProvider([
        call("mostrar_producto", items=[{"modelo": "remera", "color": "rojo"}]),
        AssistantMessage(text="Acá tenés la remera roja."),
    ])
    out = _reply_raw(provider, cat, "p3")
    assert sin_emoji(out.texto) == "Acá tenés la remera roja."
    assert len(out.medios) == 1
    assert out.medios[0].url == "https://example.com/f.jpg"
    assert "12000" in out.medios[0].caption


def test_sin_llamar_a_la_tool_no_hay_medios():
    cat = FakeCatalogo([_variante_foto("Remera", "Rojo")])
    out = _reply_raw(ScriptedProvider([AssistantMessage(text="hola")]), cat, "p4")
    assert out.medios == ()


def test_colector_es_por_turno():
    cat = FakeCatalogo([_variante_foto("Remera", "Rojo")])
    for conv in ("p5", "p6"):
        provider = ScriptedProvider([
            call("mostrar_producto", items=[{"modelo": "remera", "color": "rojo"}]),
            AssistantMessage(text="ok"),
        ])
        assert len(_reply_raw(provider, cat, conv).medios) == 1


class ListadoCatalogo:
    def __init__(self, variantes):
        self.variantes = variantes

    def buscar_variantes(self, modelo, color=None, talle=None):
        return []

    def listar_variantes(self, categoria=None):
        return self.variantes


class ListadoCaido:
    def buscar_variantes(self, modelo, color=None, talle=None):
        raise RuntimeError("sheet down")

    def listar_variantes(self, categoria=None):
        raise RuntimeError("sheet down")


def _poll(modelo, color, categoria="Polleras"):
    from business.catalogo.fuente import Variante

    return Variante(modelo=modelo, color=color, talle="M", unidades=9, precio=100, categoria=categoria, descripcion="d")


def test_listado_text_is_returned_verbatim_without_mark_or_images():
    cat = ListadoCatalogo([_poll("Pollera tubo", "negro"), _poll("Blazer", "azul", "Blazers")])
    provider = ScriptedProvider([
        call("listar_catalogo"),
        AssistantMessage(text="Tenemos polleras y blazers, ¿querés ver fotos? [RESPUESTA_AL_CLIENTE]"),
    ])
    resp = reply_completo("mostrame el catalogo", [], OWNER, FakeRetriever(), make_generate("answer"),
                          provider=provider, conversation_id="l1", catalogo=cat)
    assert "Pollera tubo - $100 - negro" in resp.texto
    assert "Blazer - $100 - azul" in resp.texto
    assert "Las fotos las mando por prenda" in resp.texto
    assert "[RESPUESTA_AL_CLIENTE]" not in resp.texto
    assert "querés ver fotos?" not in resp.texto
    assert not resp.medios


def test_listado_unknown_category_lets_model_ask():
    cat = ListadoCatalogo([])

    class SoloPolleras(ListadoCatalogo):
        def listar_variantes(self, categoria=None):
            return self.variantes if categoria is None else []

    cat = SoloPolleras([_poll("Pollera tubo", "negro")])
    provider = ScriptedProvider([
        call("listar_catalogo", categoria="zapatos"),
        AssistantMessage(text="No tenemos zapatos. Tenemos Polleras, ¿cuál querés ver?"),
    ])
    out = reply("tienen zapatos?", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="l2", catalogo=cat)
    assert out == "No tenemos zapatos. Tenemos Polleras, ¿cuál querés ver?"
    assert "[RESPUESTA_AL_CLIENTE]" not in out


def test_listado_down_is_returned_to_client_and_beats_handoff():
    provider = ScriptedProvider([
        call("listar_catalogo"),
        AssistantMessage(text=""),
    ])
    out = reply("mostrame el catalogo", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="l3", catalogo=ListadoCaido())
    assert "no puedo consultar el catálogo" in out.lower()
    assert "[RESPUESTA_AL_CLIENTE]" not in out


def test_listado_tool_registered_and_prompt_only_with_catalogo():
    with_cat = ScriptedProvider([AssistantMessage(text="a")])
    reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
          provider=with_cat, conversation_id="l4", catalogo=ListadoCatalogo([]))
    without = ScriptedProvider([AssistantMessage(text="a")])
    reply("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"),
          provider=without, conversation_id="l5")
    assert "listar_catalogo" in with_cat.calls[0][1]
    assert "listar_catalogo" in with_cat.calls[0][0][0]["content"]
    assert "listar_catalogo" not in without.calls[0][1]


def test_listado_all_photos_request_keeps_cap_and_sends_no_images():
    cat = ListadoCatalogo([_poll(f"Pollera {i}", "negro") for i in range(5)])
    provider = ScriptedProvider([
        call("listar_catalogo", categoria="polleras"),
        AssistantMessage(text="Acá van todas las fotos"),
    ])
    resp = reply_completo("mandame fotos de todas las polleras", [], OWNER, FakeRetriever(), make_generate("answer"),
                          provider=provider, conversation_id="l6", catalogo=cat)
    assert not resp.medios
    assert "Pollera 4" in resp.texto and "decime cuál querés ver" in resp.texto


def test_conversation_id_and_photo_sheet_reach_mostrar_producto():
    from business.agent.fotos_enviadas import FotosEnviadas

    class Hoja:
        def fotos_de(self, modelo, color):
            return ["https://x.test/a.jpg"], False

    enviadas = FotosEnviadas()
    cat = FakeCatalogo([_variante("Blazer", "Beige", "M")])
    provider = ScriptedProvider([
        call("mostrar_producto", items=[{"modelo": "Blazer", "color": "Beige"}]),
        AssistantMessage(text="listo"),
    ])
    out = reply("foto del blazer beige", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="5491100000000",
                catalogo=cat, fotos=Hoja(), enviadas=enviadas)
    assert enviadas.pendientes("5491100000000", "Blazer", "Beige", ["https://x.test/a.jpg"]) == []
    assert enviadas.pendientes("otra", "Blazer", "Beige", ["https://x.test/a.jpg"]) == ["https://x.test/a.jpg"]


class StubCatalogo:
    def buscar_variantes(self, modelo, color=None, talle=None):
        return [object()] if modelo.lower() in {"campera", "pollera", "chupin"} else []


def _agent_provider():
    class P:
        def chat(self, messages, tools):
            return AssistantMessage(text="ok agente")

    return P()


def test_photo_request_naming_a_model_skips_clarify_and_handoff():
    for label in ("clarify", "handoff"):
        out = reply(
            "quiero ver foto de campera", [], OWNER, FakeRetriever(), make_generate(label),
            provider=_agent_provider(), catalogo=StubCatalogo(),
        )
        assert out == "ok agente"


def test_clarify_with_model_name_goes_to_agent():
    out = reply("mostrame el chupin", [], OWNER, FakeRetriever(), make_generate("clarify"),
                provider=_agent_provider(), catalogo=StubCatalogo())
    assert out == "ok agente"


def test_pedidos_de_reserva_redirigen_sin_llamar_al_modelo():
    def explode(prompt):
        raise AssertionError("no debe llamar al modelo")

    for texto in (
        "Me separás 3 pantalones chupin en azul? Lo voy a retirar mañana",
        "reservame 2 blazers",
        "3 pantalones chupin azul y 3 pantalon chupin pasacinto verdes, lo retiro mañana",
        "apartame una campera",
    ):
        out = reply(texto, [], OWNER, FakeRetriever(), explode, provider=_agent_provider(), catalogo=StubCatalogo())
        assert "pedidos" in out.lower() and "modelos u horarios" in out and OWNER in out


def test_palabras_parecidas_a_reserva_no_redirigen():
    out = reply("mostrame foto de campera", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=_agent_provider(), catalogo=StubCatalogo())
    assert out == "ok agente"


FAKE_LISTADO = (
    "*Camperas:*\nCampera cuello redondo bengalina - $13000 - Beige, Marino\n"
    "Campera cuello redondo engomado - $13000 - Negro\n¿Querés ver fotos de alguna en específico?"
)


def test_listado_escrito_por_el_modelo_se_reintenta_y_usa_la_tool():
    cat = ListadoCatalogo([_poll("Campera bengalina", "beige", "Camperas")])
    provider = ScriptedProvider([
        AssistantMessage(text=FAKE_LISTADO),
        call("listar_catalogo", categoria="camperas"),
        AssistantMessage(text="listo"),
    ])
    resp = reply_completo("mostrame el catalogo de campera", [], OWNER, FakeRetriever(), make_generate("answer"),
                          provider=provider, conversation_id="l5", catalogo=cat)
    assert "Campera bengalina - $100 - beige" in resp.texto
    assert "engomado" not in resp.texto
    assert "Mirá todo en la web" in resp.texto


def test_listado_inventado_persistente_no_llega_al_cliente():
    cat = ListadoCatalogo([_poll("Campera bengalina", "beige", "Camperas")])
    provider = ScriptedProvider([AssistantMessage(text=FAKE_LISTADO), AssistantMessage(text=FAKE_LISTADO)])
    resp = reply_completo("mostrame el catalogo de campera", [], OWNER, FakeRetriever(), make_generate("answer"),
                          provider=provider, conversation_id="l6", catalogo=cat)
    assert "engomado" not in resp.texto


def test_multi_item_stock_answers_every_item():
    cat = FakeCatalogo([_variante("Remera", "Rojo", "T1", unidades=50), _variante("Remera", "Rojo", "T6", unidades=50)])
    provider = ScriptedProvider([
        call("consultar_stock", "c-t1", modelo="remera", talle="T1", cantidad=2),
        call("consultar_stock", "c-t6", modelo="remera", talle="T6", cantidad=1),
        AssistantMessage(text="x"),
    ])
    out = reply("2 de talle 1 y 1 de talle 6 de remera", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="s8", catalogo=cat)
    assert "2 unidades" in out and "1 unidades" in out


class _HojaMedidas:
    def talles_de(self, modelo_id):
        return ["T1"]

    def ficha(self, modelo_id, talle):
        return None


def test_consultar_medidas_se_registra_solo_con_catalogo_y_medidas():
    from business.bot import reply as reply_raw

    cat = FakeCatalogo([_variante_foto("Remera", "Rojo")])
    con = ScriptedProvider([AssistantMessage(text="a")])
    reply_raw("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"), provider=con,
              conversation_id="m1", catalogo=cat, medidas=_HojaMedidas())
    sin = ScriptedProvider([AssistantMessage(text="a")])
    reply_raw("precio del envio", [], OWNER, FakeRetriever(), make_generate("answer"), provider=sin,
              conversation_id="m2", catalogo=cat)
    assert "consultar_medidas" in con.calls[0][1]
    assert "consultar_medidas" not in sin.calls[0][1]
    assert "consultar_medidas" in con.calls[0][0][0]["content"]


def test_triage_handoff_registers_derivation_without_leaking_question():
    traced = []
    out = reply(
        "hacen bordado 5491155550001?", [], OWNER, FakeRetriever(), make_generate("handoff"),
        trace=lambda nombre, args, resultado, segundos: traced.append((nombre, args, resultado)),
    )
    assert f"https://wa.me/{OWNER}?text=" in out
    assert len(traced) == 1
    assert traced[0][0] == "derivar_a_humano"
    assert traced[0][2] == "HANDOFF_SOLICITADO"
    assert "5491155550001" not in traced[0][1]


def test_triage_handoff_repeated_within_cooldown_does_not_resend_link():
    traced = []
    out = reply(
        "me derivas con una persona?", [], OWNER, FakeRetriever(), make_generate("handoff"),
        ya_derivo=lambda: True,
        trace=lambda *a: traced.append(a),
    )
    assert "wa.me" not in out
    assert "equipo" in out
    assert traced == []


def test_empty_reply_on_curvas_without_model_asks_which_model():
    from business.bot import CURVA_ASK_MODEL

    provider = ScriptedProvider([AssistantMessage(text="")])
    out = reply("Te agrego 3 curvas", [], OWNER, FakeRetriever(), make_generate("answer"),
                provider=provider, conversation_id="c-curva")
    assert out == CURVA_ASK_MODEL

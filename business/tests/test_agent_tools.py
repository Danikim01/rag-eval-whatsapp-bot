import pytest

from business.agent.tools_catalog import (
    build_buscar_info,
    build_derivar_a_humano,
    HANDOFF_SIGNAL,
    HANDOFF_COOLDOWN_SECONDS,
)
from business.loader import Chunk

class FakeRetriever:
    def __init__(self, chunks):
        self.chunks = chunks
        self.calls = []

    def retrieve(self, question, k=4):
        self.calls.append((question, k))
        return self.chunks[:k]


def test_buscar_info_returns_chunk_text():
    retriever = FakeRetriever(
        [Chunk(id="a", text="Horario: lunes a viernes de 9 a 18.", source="faq.md"),
         Chunk(id="b", text="Aceptamos efectivo y transferencia.", source="faq.md")]
    )
    tool = build_buscar_info(retriever, k=2)
    out = tool.run({"consulta": "horario"})
    assert "Horario: lunes a viernes de 9 a 18." in out
    assert "Aceptamos efectivo y transferencia." in out
    assert retriever.calls == [("horario", 2)]


def test_buscar_info_without_results_says_so():
    tool = build_buscar_info(FakeRetriever([]), k=4)
    out = tool.run({"consulta": "algo"})
    assert out.strip() != ""
    assert "sin resultados" in out.lower()


def test_buscar_info_rejects_empty_query():
    tool = build_buscar_info(FakeRetriever([]), k=4)
    out = tool.run({"consulta": ""})
    assert out.startswith("Error en los argumentos de buscar_info")



class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _derivar(clock: FakeClock, store: dict[str, float] | None = None, conversation: str = "conv-1"):
    return build_derivar_a_humano(conversation, clock=clock, store=store if store is not None else {})


def test_derivar_first_call_returns_handoff_signal():
    tool = _derivar(FakeClock())
    assert tool.run({"motivo": "quiere estampar su logo"}) == HANDOFF_SIGNAL


def test_derivar_second_call_within_hour_does_not_repeat():
    clock = FakeClock()
    tool = _derivar(clock)
    tool.run({"motivo": "reclamo"})
    clock.now += HANDOFF_COOLDOWN_SECONDS - 1
    result = tool.run({"motivo": "reclamo otra vez"})
    assert HANDOFF_SIGNAL not in result
    assert "derivaci" in result.lower()


def test_derivar_allowed_again_after_hour():
    clock = FakeClock()
    tool = _derivar(clock)
    tool.run({"motivo": "reclamo"})
    clock.now += HANDOFF_COOLDOWN_SECONDS
    assert tool.run({"motivo": "reclamo"}) == HANDOFF_SIGNAL


def test_derivar_cooldown_is_per_conversation():
    clock = FakeClock()
    store: dict[str, float] = {}
    a = _derivar(clock, store, "conv-a")
    b = _derivar(clock, store, "conv-b")
    a.run({"motivo": "reclamo"})
    assert b.run({"motivo": "reclamo"}) == HANDOFF_SIGNAL


def test_derivar_rejects_empty_and_too_long_motivo():
    tool = _derivar(FakeClock())
    assert tool.run({"motivo": ""}).startswith("Error en los argumentos de derivar_a_humano")
    assert tool.run({"motivo": "x" * 301}).startswith("Error en los argumentos de derivar_a_humano")


def test_derivar_schema_has_no_phone_argument():
    props = _derivar(FakeClock()).spec()["parameters"]["properties"]
    assert set(props) == {"motivo"}


def test_derivar_rejected_call_does_not_consume_cooldown():
    clock = FakeClock()
    tool = _derivar(clock)
    tool.run({"motivo": ""})
    assert tool.run({"motivo": "reclamo"}) == HANDOFF_SIGNAL


def test_derivar_libera_conversaciones_con_cooldown_vencido():
    store: dict[str, float] = {}
    clock = FakeClock(0.0)
    for i in range(20):
        _derivar(clock, store, f"c{i}").run({"motivo": "x"})
    clock.now = HANDOFF_COOLDOWN_SECONDS + 1
    _derivar(clock, store, "nueva").run({"motivo": "x"})
    assert list(store) == ["nueva"]

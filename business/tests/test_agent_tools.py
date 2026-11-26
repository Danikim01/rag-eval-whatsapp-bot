import pytest

from business.agent.tools_catalog import (
    build_buscar_info,
    build_derivar_a_humano,
    HANDOFF_SIGNAL,
    HANDOFF_REPEAT_NOTICE,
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



def _derivar(ya_derivo=None, conversation: str = "conv-1"):
    if ya_derivo is None:
        return build_derivar_a_humano(conversation)
    return build_derivar_a_humano(conversation, ya_derivo=ya_derivo)


def test_derivar_first_call_returns_handoff_signal():
    tool = _derivar()
    assert tool.run({"motivo": "quiere estampar su logo"}) == HANDOFF_SIGNAL


def test_derivar_when_already_derived_does_not_repeat():
    tool = _derivar(lambda: True)
    result = tool.run({"motivo": "reclamo otra vez"})
    assert result == HANDOFF_REPEAT_NOTICE
    assert HANDOFF_SIGNAL not in result
    assert "derivaci" in result.lower()


def test_derivar_consults_ya_derivo_on_every_call():
    estado = {"derivo": False}
    tool = _derivar(lambda: estado["derivo"])
    assert tool.run({"motivo": "reclamo"}) == HANDOFF_SIGNAL
    estado["derivo"] = True
    assert tool.run({"motivo": "reclamo"}) == HANDOFF_REPEAT_NOTICE
    estado["derivo"] = False
    assert tool.run({"motivo": "reclamo"}) == HANDOFF_SIGNAL


def test_derivar_rejects_empty_and_too_long_motivo():
    tool = _derivar()
    assert tool.run({"motivo": ""}).startswith("Error en los argumentos de derivar_a_humano")
    assert tool.run({"motivo": "x" * 301}).startswith("Error en los argumentos de derivar_a_humano")


def test_derivar_schema_has_no_phone_argument():
    props = _derivar().spec()["parameters"]["properties"]
    assert set(props) == {"motivo"}


def test_derivar_rejected_call_does_not_consult_ya_derivo():
    llamadas = []
    tool = _derivar(lambda: llamadas.append(1) or False)
    tool.run({"motivo": ""})
    assert llamadas == []

import time
from typing import Callable

from pydantic import BaseModel, Field

from business.agent.tools import Tool
from business.rag import Retriever

MAX_UNITS = 500
HANDOFF_SIGNAL = "HANDOFF_SOLICITADO"
HANDOFF_COOLDOWN_SECONDS = 3600
HANDOFF_REPEAT_NOTICE = (
    "La derivacion ya fue solicitada hace menos de una hora para esta conversacion. "
    "No la repitas: avisale al cliente que una persona del equipo ya tiene su consulta."
)


class BuscarInfoArgs(BaseModel):
    consulta: str = Field(min_length=1, max_length=500, description="Pregunta o tema a buscar en la base de conocimiento")


class DerivarArgs(BaseModel):
    motivo: str = Field(min_length=1, max_length=300, description="Motivo breve de la derivacion")


def build_buscar_info(retriever: Retriever, k: int) -> Tool:
    def buscar_info(args: BuscarInfoArgs) -> str:
        """Busca informacion del negocio (horarios, politicas, articulos, precios). Arg consulta: texto a buscar."""
        chunks = retriever.retrieve(args.consulta, k=k)
        if not chunks:
            return "Sin resultados para esa consulta."
        return "\n\n".join(c.text for c in chunks)

    return Tool("buscar_info", buscar_info.__doc__ or "", BuscarInfoArgs, buscar_info)


def build_derivar_a_humano(
    conversation_id: str,
    clock: Callable[[], float] = time.time,
    store: dict[str, float] | None = None,
) -> Tool:
    last_handoff: dict[str, float] = store if store is not None else {}

    def derivar_a_humano(args: DerivarArgs) -> str:
        """Deriva la conversacion a una persona del equipo (reclamos, pedidos personalizados, confirmar pedidos). Arg motivo: razon breve."""
        now = clock()
        previous = last_handoff.get(conversation_id)
        if previous is not None and now - previous < HANDOFF_COOLDOWN_SECONDS:
            return HANDOFF_REPEAT_NOTICE
        for otra in [c for c, t in last_handoff.items() if now - t >= HANDOFF_COOLDOWN_SECONDS]:
            del last_handoff[otra]
        last_handoff[conversation_id] = now
        return HANDOFF_SIGNAL

    return Tool("derivar_a_humano", derivar_a_humano.__doc__ or "", DerivarArgs, derivar_a_humano)

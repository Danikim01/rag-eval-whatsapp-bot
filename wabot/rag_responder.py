import os
from datetime import date

import chromadb

from modamayor.agent.provider import build_tool_provider
from modamayor.agent.fotos_enviadas import FotosEnviadas
from modamayor.bot import reply
from modamayor.catalogo.fotos import FotosSheet
from modamayor.catalogo.sheet import ENV_URL, SheetCatalogo
from modamayor.curation import build_chunks, load_facts
from modamayor.llm import build_embedder, build_generator
from modamayor.rag import Retriever
from modamayor.respuesta import Respuesta
from modamayor.run_eval import FACTS_PATH
from wabot.orders import OrderStore


def build_responder(owner_number: str, orders: OrderStore | None = None):
    today = os.environ.get("WABOT_TODAY") or date.today().isoformat()
    facts = load_facts(FACTS_PATH)
    generate = build_generator()
    provider = build_tool_provider() if os.environ.get("WABOT_AGENT") == "1" else None
    catalogo = SheetCatalogo.from_env() if os.environ.get(ENV_URL) else None
    fotos = FotosSheet.from_env()
    enviadas = FotosEnviadas.desde_env()
    retriever = Retriever(chromadb.EphemeralClient(), build_embedder(), "modamayor", build_chunks(facts, today))

    def respond(text: str, history: list[tuple[str, str]], conversation: str) -> Respuesta:
        return reply(text, history, owner_number, retriever, generate, today=today, facts=facts, provider=provider, catalogo=catalogo, conversation_id=conversation, fotos=fotos, enviadas=enviadas, orders=orders)

    return respond

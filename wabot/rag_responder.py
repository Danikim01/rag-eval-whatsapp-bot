import os
from datetime import date

import chromadb

from business.agent.provider import build_tool_provider
from business.agent.fotos_enviadas import FotosEnviadas
from business.bot import reply
from business.catalogo.fotos import FotosSheet
from business.catalogo.sheet import ENV_URL, SheetCatalogo
from business.loader import Chunk
from business.llm import build_embedder, build_generator
from business.rag import Retriever
from business.respuesta import Respuesta
from business.tenant import load_tenant
from wabot.orders import OrderStore


def _chunks(catalogo: SheetCatalogo | None) -> list[Chunk]:
    if catalogo is None:
        return []
    modelos: dict[str, list] = {}
    for v in catalogo.listar_variantes():
        modelos.setdefault(v.modelo, []).append(v)
    chunks = []
    for i, (nombre, vs) in enumerate(modelos.items()):
        talles = ", ".join(sorted({v.talle for v in vs}))
        colores = ", ".join(sorted({v.color for v in vs}))
        texto = f"{nombre} ({vs[0].categoria}): {vs[0].descripcion or ''} Precio {vs[0].precio}. Talles: {talles}. Colores: {colores}."
        chunks.append(Chunk(id=f"modelo-{i}", text=texto, source="catalogo"))
    return chunks


def build_responder(owner_number: str, orders: OrderStore | None = None):
    today = os.environ.get("WABOT_TODAY") or date.today().isoformat()
    generate = build_generator()
    provider = build_tool_provider() if os.environ.get("WABOT_AGENT") == "1" else None
    catalogo = SheetCatalogo.from_env() if os.environ.get(ENV_URL) else None
    fotos = FotosSheet.from_env()
    enviadas = FotosEnviadas.desde_env()
    retriever = Retriever(chromadb.EphemeralClient(), build_embedder(), load_tenant().id, _chunks(catalogo))

    def respond(text: str, history: list[tuple[str, str]], conversation: str) -> Respuesta:
        return reply(text, history, owner_number, retriever, generate, today=today, provider=provider, catalogo=catalogo, conversation_id=conversation, fotos=fotos, enviadas=enviadas, orders=orders)

    return respond

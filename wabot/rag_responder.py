import logging
import os
from datetime import date

import chromadb

from business.agent.provider import build_tool_provider
from business.agent.tools_catalog import HANDOFF_COOLDOWN_SECONDS, HANDOFF_SIGNAL
from business.agent.fotos_enviadas import FotosEnviadas
from business.bot import reply
from business.catalogo.fotos import ENV_URL as FOTOS_ENV_URL, FotosSheet
from business.catalogo.medidas import ENV_DETALLE, ENV_MEDIDAS, MedidasSheet
from business.catalogo.sheet import ENV_URL, SheetCatalogo
from business.estado import EstadoStore
from business.loader import Chunk
from business.negocio import cargar_negocio
from business.llm import build_embedder, build_generator
from business.rag import Retriever
from business.respuesta import Respuesta
from business.tenant import load_tenant
from wabot.orders import OrderStore
from wabot.privacidad import hmac_cliente
from wabot.trazas import NoopTracer, Tracer

log = logging.getLogger("wabot")


def cargar_fotos() -> FotosSheet | None:
    fotos = FotosSheet.from_env()
    if fotos is None:
        log.warning("%s ausente: el bot no enviara fotos", FOTOS_ENV_URL)
    return fotos


def cargar_medidas() -> MedidasSheet | None:
    medidas = MedidasSheet.from_env()
    if medidas is None:
        log.warning("%s o %s ausente: el bot no respondera medidas", ENV_MEDIDAS, ENV_DETALLE)
    return medidas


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


def _cerrar(run, desenlace: str) -> None:
    if run is None:
        return
    try:
        run.finish(desenlace)
    except Exception:
        log.warning("tracer: no se pudo cerrar la corrida")


def build_responder(
    owner_number: str,
    orders: OrderStore | None = None,
    estados: EstadoStore | None = None,
    tracer: Tracer | None = None,
    hmac_key: str = "",
):
    tracer = tracer or NoopTracer()
    today = os.environ.get("WABOT_TODAY") or date.today().isoformat()
    generate = build_generator()
    provider = build_tool_provider() if os.environ.get("WABOT_AGENT") == "1" else None
    catalogo = SheetCatalogo.from_env() if os.environ.get(ENV_URL) else None
    fotos = cargar_fotos()
    enviadas = FotosEnviadas.desde_env()
    medidas = cargar_medidas()
    tenant = load_tenant()
    retriever = Retriever(chromadb.EphemeralClient(), build_embedder(), tenant.id, [*_chunks(catalogo), *cargar_negocio(tenant.negocio_md)])

    def respond(text: str, history: list[tuple[str, str]], conversation: str) -> Respuesta:
        run = None
        trace = None
        cliente = hmac_cliente(hmac_key, conversation)
        derivo = False

        def registrar(nombre: str, argumentos: str, resultado: str, segundos: float) -> None:
            nonlocal derivo
            if resultado == HANDOFF_SIGNAL:
                derivo = True
            if run is not None:
                run.tool(nombre, argumentos, resultado, segundos)

        def ya_derivo() -> bool:
            if derivo:
                return True
            try:
                return tracer.derivo_reciente(cliente, HANDOFF_COOLDOWN_SECONDS)
            except Exception:
                return False

        try:
            run = tracer.start(cliente, secretos=(conversation,))
        except Exception:
            log.warning("tracer: no se pudo abrir la corrida")
        trace = registrar
        try:
            respuesta = reply(text, history, owner_number, retriever, generate, today=today, provider=provider, catalogo=catalogo, conversation_id=conversation, fotos=fotos, enviadas=enviadas, orders=orders, medidas=medidas, estados=estados, trace=trace, ya_derivo=ya_derivo)
        except Exception:
            _cerrar(run, "error")
            raise
        _cerrar(run, "derivado" if derivo else "respondido")
        return respuesta

    return respond

import re
from typing import Callable

from business.agent.loop import run_turn
from business.agent.prompt import build_system_prompt
from business.agent.media import MediaCollector
from business.agent.provider import ToolProvider
from business.agent.tools import Tool
from business.agent.tools_catalog import (
    HANDOFF_SIGNAL,
    build_buscar_info,
    build_derivar_a_humano,
)
from business.agent.tools_listado import LISTADO_DOWN_NOTICE, build_listar_catalogo
from business.agent.fotos_enviadas import FotosEnviadas
from business.agent.tools_pedido import build_armar_borrador
from business.agent.tools_producto import FotosPorColor, build_mostrar_producto
from business.agent.tools_stock import STOCK_ASK_ALL, STOCK_DOWN_NOTICE, build_consultar_stock, client_text, es_consulta_stock
from business.catalogo.fuente import FuenteCatalogo
from business.rag import Retriever, answer
from business.respuesta import Respuesta
from business.triage import History, clarify_message, handoff_message, triage
from wabot.orders import OrderStore

HANDOFF_REASON = "consulta que el asistente no puede resolver"
HISTORY_TURNS = 6
PHOTOS_FALLBACK = "Acá tenés las fotos."
FABRICATED_DRAFT_FALLBACK = "Para armar tu pedido necesito confirmar modelo, color, talle y cantidad. ¿Me los repetís así lo armo bien?"
FABRICATED_DRAFT_PATTERN = re.compile(r"arm[eé] tu pedido|total:\s*\$", re.IGNORECASE)
FABRICATED_DRAFT_RETRY = (
    "No llamaste armar_borrador_pedido, así que ese resumen es inventado y no existe ningún pedido. "
    "Llamá armar_borrador_pedido ahora con las prendas que el cliente pidió en la conversación y respondé solo con lo que devuelva."
)
FABRICATED_LISTING_PATTERN = re.compile(r"-\s*\$\s*\d[\d.,]*\s*-")
FABRICATED_LISTING_RETRY = (
    "No llamaste listar_catalogo, así que ese listado es inventado. "
    "Llamá listar_catalogo ahora, con categoria solo si el cliente la nombró, y no escribas el listado."
)
FABRICATED_LISTING_FALLBACK = "No pude armar el listado ahora. Decime qué prenda buscás y te cuento si la tenemos."
EMPTY_REPLY_FALLBACK = "Perdoná, no pude procesar tu consulta. ¿Me la repetís?"

CLIENT_TEXT_TOOLS = {"consultar_stock", "listar_catalogo", "armar_borrador_pedido"}

YES_PATTERN = re.compile(
    r"^\W*(si|sí|dale|ok|okey|oka|confirmo|confirmar|confirmado|de acuerdo|listo)(\W+(confirmo|dale|gracias))?\W*$",
    re.IGNORECASE,
)
NO_PATTERN = re.compile(r"^\W*(no|no gracias|cancelar|cancela|cancelalo|mejor no)\W*$", re.IGNORECASE)
PEDIDO_CONFIRMADO = "Listo, tu pedido quedó enviado a aprobación. Te avisamos apenas lo revise una persona del equipo."
PEDIDO_CANCELADO = "Listo, cancelé el pedido. Si querés armar otro, decime qué necesitás."

_DEFAULT_HANDOFF_STORE: dict[str, float] = {}


def _history_messages(history: History) -> list[dict[str, str]]:
    return [
        {"role": "user" if role == "user" else "assistant", "content": content}
        for role, content in history[-HISTORY_TURNS:]
    ]


def _contexto_cliente(question: str, history: History) -> str:
    previos = [content for role, content in history[-HISTORY_TURNS:] if role == "user"]
    return " ".join([*previos[-3:], question])


def _last_client_text(messages: list[dict]) -> str | None:
    for m in reversed(messages):
        if m.get("role") == "tool" and m.get("name") in CLIENT_TEXT_TOOLS:
            return client_text(m.get("content", ""))
    return None


def _fabricated_draft(result) -> bool:
    if not FABRICATED_DRAFT_PATTERN.search(result.text):
        return False
    return not any(m.get("role") == "tool" and m.get("name") == "armar_borrador_pedido" for m in result.messages)


def _fabricated_listing(result) -> bool:
    if not FABRICATED_LISTING_PATTERN.search(result.text):
        return False
    return not any(m.get("role") == "tool" and m.get("name") in CLIENT_TEXT_TOOLS for m in result.messages)


def _agent_reply(
    question: str,
    history: History,
    owner_number: str,
    retriever: Retriever,
    provider: ToolProvider,
    today: str | None,
    k: int,
    conversation_id: str,
    handoff_store: dict[str, float],
    catalogo: FuenteCatalogo | None = None,
    fotos: FotosPorColor | None = None,
    enviadas: FotosEnviadas | None = None,
    orders: OrderStore | None = None,
) -> Respuesta:
    collector = MediaCollector()
    contexto = _contexto_cliente(question, history)
    tools: list[Tool] = [
        build_buscar_info(retriever, k),
        build_derivar_a_humano(conversation_id, store=handoff_store),
    ]
    if catalogo is not None:
        tools.append(build_consultar_stock(catalogo, pregunta=contexto))
        tools.append(build_mostrar_producto(catalogo, collector, fotos, enviadas, conversation_id))
        tools.append(build_listar_catalogo(catalogo))
        if orders is not None:
            tools.append(build_armar_borrador(catalogo, orders, conversation_id, pregunta=contexto))
    messages = [
        {"role": "system", "content": build_system_prompt(today, with_stock=catalogo is not None, with_pedidos=catalogo is not None and orders is not None)},
        *_history_messages(history),
        {"role": "user", "content": question},
    ]
    result = run_turn(messages, tools, provider)
    if orders is not None and _fabricated_draft(result):
        retry = [
            *result.messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": FABRICATED_DRAFT_RETRY},
        ]
        result = run_turn(retry, tools, provider)
    if catalogo is not None and _fabricated_listing(result):
        retry = [
            *result.messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": FABRICATED_LISTING_RETRY},
        ]
        result = run_turn(retry, tools, provider)
        if _fabricated_listing(result):
            return Respuesta(FABRICATED_LISTING_FALLBACK)
    stock_text = _last_client_text(result.messages)
    if stock_text in (client_text(STOCK_DOWN_NOTICE), client_text(LISTADO_DOWN_NOTICE)):
        return Respuesta(stock_text)
    handed_off = any(m.get("role") == "tool" and m.get("content") == HANDOFF_SIGNAL for m in result.messages)
    if handed_off:
        return Respuesta(handoff_message(owner_number, question, HANDOFF_REASON))
    if stock_text is not None:
        return Respuesta(stock_text)
    if catalogo is not None and es_consulta_stock(question, catalogo):
        return Respuesta(STOCK_ASK_ALL)
    if not result.text.strip():
        if collector.imagenes():
            return Respuesta(PHOTOS_FALLBACK, collector.imagenes())
        return Respuesta(EMPTY_REPLY_FALLBACK)
    if orders is not None and FABRICATED_DRAFT_PATTERN.search(result.text):
        return Respuesta(FABRICATED_DRAFT_FALLBACK, collector.imagenes())
    return Respuesta(result.text, collector.imagenes())


ORDER_REDIRECT = "Para pedidos escribinos a https://wa.me/{owner}. Este número es solo para preguntas de modelos u horarios."
ORDER_PATTERN = re.compile(r"\b(separ\w*|reserv\w*|apart\w*|retir\w*)\b", re.IGNORECASE)

PHOTO_WORDS = {"foto", "fotos", "imagen", "imagenes"}


def _palabras(texto: str) -> set[str]:
    return set(re.findall(r"[a-záéíóúñ]+", texto.lower()))


def _nombra_modelo(question: str, catalogo: FuenteCatalogo) -> bool:
    for palabra in _palabras(question):
        if len(palabra) < 4:
            continue
        try:
            if catalogo.buscar_variantes(palabra):
                return True
        except Exception:
            return False
    return False


def _catalog_action(action: str, question: str, catalogo: FuenteCatalogo | None) -> str:
    if catalogo is None or action == "answer":
        return action
    if action == "clarify" and _nombra_modelo(question, catalogo):
        return "answer"
    if _palabras(question) & PHOTO_WORDS:
        return "answer"
    return action


def _resolver_borrador(question: str, conversation_id: str, orders: OrderStore) -> str | None:
    es_si = YES_PATTERN.match(question) is not None
    es_no = NO_PATTERN.match(question) is not None
    if not (es_si or es_no):
        return None
    borrador = orders.borrador_abierto(conversation_id)
    if borrador is None:
        return None
    if es_si:
        return PEDIDO_CONFIRMADO if orders.confirmar(borrador.id) else None
    return PEDIDO_CANCELADO if orders.cancelar(borrador.id) else None


def reply(
    question: str,
    history: History,
    owner_number: str,
    retriever: Retriever,
    generate: Callable[[str], str],
    today: str | None = None,
    k: int = 4,
    provider: ToolProvider | None = None,
    conversation_id: str = "default",
    handoff_store: dict[str, float] | None = None,
    catalogo: FuenteCatalogo | None = None,
    fotos: FotosPorColor | None = None,
    enviadas: FotosEnviadas | None = None,
    orders: OrderStore | None = None,
) -> Respuesta:
    if orders is not None:
        resuelto = _resolver_borrador(question, conversation_id, orders)
        if resuelto is not None:
            return Respuesta(resuelto)
    if provider is not None and catalogo is not None and ORDER_PATTERN.search(question):
        return Respuesta(ORDER_REDIRECT.format(owner=owner_number))
    action = triage(question, history, generate)
    if provider is not None:
        action = _catalog_action(action, question, catalogo)
    if action == "clarify":
        return Respuesta(clarify_message())
    if action == "handoff":
        return Respuesta(handoff_message(owner_number, question, HANDOFF_REASON))
    if provider is None:
        return Respuesta(answer(question, retriever, k=k, today=today, generate=generate, history=history))
    store = _DEFAULT_HANDOFF_STORE if handoff_store is None else handoff_store
    return _agent_reply(
        question, history, owner_number, retriever, provider, today, k, conversation_id, store, catalogo, fotos, enviadas, orders
    )

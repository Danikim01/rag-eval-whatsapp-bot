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
from business.agent.tools_medidas import build_consultar_medidas
from business.catalogo.fuente import FuenteCatalogo
from business.catalogo.medidas import MedidasSheet
from business.estado import EstadoCollector, EstadoStore
from business.rag import Retriever, answer
from business.respuesta import Respuesta
from business.tono import SALUDO_CORTO, con_emoji, es_saludo, intro_message
from business.triage import HANDOFF_ALREADY_MESSAGE, History, clarify_message, handoff_message, triage
from wabot.orders import OrderStore

HANDOFF_REASON = "consulta que el asistente no puede resolver"
HISTORY_TURNS = 12
PHOTOS_FALLBACK = "Acá tenés las fotos."
FABRICATED_DRAFT_FALLBACK = "Para armar tu pedido necesito confirmar modelo, color, talle y cantidad. ¿Me los repetís así lo armo bien?"
NOT_SENT_PATTERN = re.compile(r"\bno\b[^.?!\n]{0,40}\b(envi\w*|lleg\w*|registr\w*|recib\w*|en proceso)|\b(a[uú]n|todav[ií]a) no\b[^.?!\n]{0,30}\bconfirm\w*", re.IGNORECASE)
ALREADY_SENT = "Tu pedido N° {id} ya está confirmado y enviado a aprobación. Te avisamos apenas lo revise una persona del equipo."
FABRICATED_DRAFT_PATTERN = re.compile(r"arm[eé] tu pedido|borrador de tu pedido|total:\s*\$", re.IGNORECASE)
FABRICATED_DRAFT_RETRY = (
    "No llamaste armar_borrador_pedido, así que ese resumen es inventado y no existe ningún pedido. "
    "Llamá armar_borrador_pedido ahora con las prendas que el cliente pidió en la conversación y respondé solo con lo que devuelva."
)
FABRICATED_LISTING_PATTERN = re.compile(r"-\s*\$\s*\d[\d.,]*\s*-")
STOCK_TOOL_RETRY = (
    "No llamaste consultar_stock, así que no sabés si hay stock. "
    "Llamala ahora una vez por cada prenda que el cliente nombró, con el modelo, color, talle y cantidad que haya dicho."
)
FABRICATED_LISTING_RETRY = (
    "No llamaste listar_catalogo, así que ese listado es inventado. "
    "Llamá listar_catalogo ahora, con categoria solo si el cliente la nombró, y no escribas el listado."
)
FABRICATED_LISTING_FALLBACK = "No pude armar el listado ahora. Decime qué prenda buscás y te cuento si la tenemos."
EMPTY_REPLY_FALLBACK = "Perdoná, no pude procesar tu consulta. ¿Me la repetís?"
CURVA_ASK_MODEL = "Dale, ¿de qué modelo querés la curva?"
CURVA_PATTERN = re.compile(r"\bcurvas?\b", re.IGNORECASE)

CLIENT_TEXT_TOOLS = {"consultar_stock", "listar_catalogo", "armar_borrador_pedido"}

YES_PATTERN = re.compile(
    r"^\W*(si|sí|dale|ok|okey|oka|confirmo|confirmar|confirmado|de acuerdo|listo)(\W+(confirmo|confirmar|confirmado|dale|gracias))?\W*$",
    re.IGNORECASE,
)
NO_PATTERN = re.compile(r"^\W*(no|no gracias|cancelar|cancela|cancelalo|mejor no)\W*$", re.IGNORECASE)
PEDIDO_CONFIRMADO = "Listo, tu pedido quedó confirmado y cerrado definitivamente: ya está enviado a aprobación y no se le pueden agregar prendas. Si querés algo más, armamos un pedido nuevo. Te avisamos apenas lo revise una persona del equipo."
PEDIDO_CANCELADO = "Listo, cancelé el pedido. Si querés armar otro, decime qué necesitás."



def _history_messages(history: History) -> list[dict[str, str]]:
    return [
        {"role": "user" if role == "user" else "assistant", "content": content}
        for role, content in history[-HISTORY_TURNS:]
    ]


def _contexto_cliente(question: str, history: History) -> str:
    previos = [content for role, content in history[-HISTORY_TURNS:] if role == "user"]
    return " ".join([*previos[-3:], question])


def _item_key(name: str, arguments: dict) -> tuple:
    if name != "consultar_stock":
        return (name,)
    return tuple(str(arguments.get(k) or "").strip().lower() for k in ("modelo", "color", "talle")) + (name,)


BORRADOR_PREFIX = "Este es el borrador de tu pedido"


def _last_client_text(messages: list[dict]) -> str | None:
    argumentos = {
        tc.id: tc.arguments
        for m in messages
        if m.get("role") == "assistant"
        for tc in m.get("tool_calls") or []
    }
    por_item: dict[tuple, str] = {}
    for m in messages:
        if m.get("role") == "tool" and m.get("name") in CLIENT_TEXT_TOOLS:
            texto = client_text(m.get("content", ""))
            if texto is None:
                continue
            clave = _item_key(m["name"], argumentos.get(m.get("tool_call_id"), {}))
            por_item.pop(clave, None)
            por_item[clave] = texto
    textos = list(dict.fromkeys(por_item.values()))
    if not textos:
        return None
    if len(textos) > 1:
        down = {client_text(STOCK_DOWN_NOTICE), client_text(LISTADO_DOWN_NOTICE)}
        ok = [t for t in textos if t not in down]
        textos = ok or textos[-1:]
        borradores = [t for t in textos if t.startswith(BORRADOR_PREFIX)]
        if borradores:
            textos = borradores[-1:]
    return "\n\n".join(textos)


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
    ya_derivo: Callable[[], bool],
    catalogo: FuenteCatalogo | None = None,
    fotos: FotosPorColor | None = None,
    enviadas: FotosEnviadas | None = None,
    orders: OrderStore | None = None,
    medidas: MedidasSheet | None = None,
    estados: EstadoStore | None = None,
    trace: Callable[[str, str, str, float], None] | None = None,
) -> Respuesta:
    estado = EstadoCollector()
    previo = estados.get(conversation_id) if estados is not None else None
    bloque = previo.render(enviadas.modelos(conversation_id) if enviadas else None) if previo else ""
    respuesta = _agent_turn(
        question, history, owner_number, retriever, provider, today, k, conversation_id,
        ya_derivo, catalogo, fotos, enviadas, orders, medidas, estado, bloque, trace,
    )
    if estados is not None:
        try:
            nuevo = estado.aplicar(previo)
            if nuevo is not None and nuevo is not previo:
                estados.save(conversation_id, nuevo)
        except Exception:
            pass
    return respuesta


def _agent_turn(
    question: str,
    history: History,
    owner_number: str,
    retriever: Retriever,
    provider: ToolProvider,
    today: str | None,
    k: int,
    conversation_id: str,
    ya_derivo: Callable[[], bool],
    catalogo: FuenteCatalogo | None,
    fotos: FotosPorColor | None,
    enviadas: FotosEnviadas | None,
    orders: OrderStore | None,
    medidas: MedidasSheet | None,
    estado: EstadoCollector,
    bloque: str,
    trace: Callable[[str, str, str, float], None] | None = None,
) -> Respuesta:
    collector = MediaCollector()
    contexto = _contexto_cliente(question, history)
    tools: list[Tool] = [
        build_buscar_info(retriever, k),
        build_derivar_a_humano(conversation_id, ya_derivo=ya_derivo),
    ]
    if catalogo is not None:
        tools.append(build_consultar_stock(catalogo, pregunta=contexto, estado=estado))
        tools.append(build_mostrar_producto(catalogo, collector, fotos, enviadas, conversation_id, pregunta=contexto, estado=estado))
        tools.append(build_listar_catalogo(catalogo))
        if medidas is not None:
            tools.append(build_consultar_medidas(catalogo, medidas))
        if orders is not None:
            tools.append(build_armar_borrador(catalogo, orders, conversation_id, pregunta=contexto, estado=estado))
    sistema = build_system_prompt(today, with_stock=catalogo is not None, with_pedidos=catalogo is not None and orders is not None, with_medidas=catalogo is not None and medidas is not None)
    if bloque:
        sistema = f"{sistema}\n\n{bloque}"
    messages = [
        {"role": "system", "content": sistema},
        *_history_messages(history),
        {"role": "user", "content": question},
    ]
    result = run_turn(messages, tools, provider, on_tool=trace)
    if orders is not None and _fabricated_draft(result):
        retry = [
            *result.messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": FABRICATED_DRAFT_RETRY},
        ]
        result = run_turn(retry, tools, provider, on_tool=trace)
    if catalogo is not None and _fabricated_listing(result):
        retry = [
            *result.messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": FABRICATED_LISTING_RETRY},
        ]
        result = run_turn(retry, tools, provider, on_tool=trace)
        if _fabricated_listing(result):
            return Respuesta(FABRICATED_LISTING_FALLBACK)
    stock_text = _last_client_text(result.messages)
    if stock_text in (client_text(STOCK_DOWN_NOTICE), client_text(LISTADO_DOWN_NOTICE)):
        return Respuesta(stock_text)
    handed_off = any(m.get("role") == "tool" and m.get("content") == HANDOFF_SIGNAL for m in result.messages)
    if handed_off:
        return Respuesta(handoff_message(owner_number, question, HANDOFF_REASON))
    if stock_text is None and catalogo is not None and es_consulta_stock(question, catalogo):
        retry = [
            *result.messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": STOCK_TOOL_RETRY},
        ]
        result = run_turn(retry, tools, provider, on_tool=trace)
        stock_text = _last_client_text(result.messages)
        if any(m.get("role") == "tool" and m.get("content") == HANDOFF_SIGNAL for m in result.messages):
            return Respuesta(handoff_message(owner_number, question, HANDOFF_REASON))
    if stock_text is not None:
        return Respuesta(stock_text)
    if catalogo is not None and es_consulta_stock(question, catalogo):
        return Respuesta(STOCK_ASK_ALL)
    if not result.text.strip():
        if collector.imagenes():
            return Respuesta(PHOTOS_FALLBACK, collector.imagenes())
        if CURVA_PATTERN.search(question) and "Modelo en foco" not in bloque:
            return Respuesta(CURVA_ASK_MODEL)
        return Respuesta(EMPTY_REPLY_FALLBACK)
    if orders is not None and FABRICATED_DRAFT_PATTERN.search(result.text):
        return Respuesta(FABRICATED_DRAFT_FALLBACK, collector.imagenes())
    if orders is not None and NOT_SENT_PATTERN.search(result.text) and orders.borrador_abierto(conversation_id) is None:
        vivo = orders.ultimo_pedido_vivo(conversation_id)
        if vivo is not None:
            return Respuesta(ALREADY_SENT.format(id=vivo.id))
    return Respuesta(result.text, collector.imagenes())


ORDER_REDIRECT = "Para pedidos escribinos a https://wa.me/{owner}. Este número es solo para preguntas de modelos u horarios."
ORDER_PATTERN = re.compile(r"\b(sep[aá]r\w*|reserv\w*|apart\w*|retir\w*)\b", re.IGNORECASE)
PURCHASE_PATTERN = re.compile(r"\b(sep[aá]r\w*|reserv\w*|apart\w*|agreg[aá]\w*|sum[aá]\w*|anot[aá]\w*)\b", re.IGNORECASE)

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


def _catalog_action(action: str, question: str, catalogo: FuenteCatalogo | None, orders: OrderStore | None = None) -> str:
    if catalogo is None or action == "answer":
        return action
    if action == "handoff" and orders is not None and PURCHASE_PATTERN.search(question):
        return "answer"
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


def _reply_raw(
    question: str,
    history: History,
    owner_number: str,
    retriever: Retriever,
    generate: Callable[[str], str],
    today: str | None = None,
    k: int = 4,
    provider: ToolProvider | None = None,
    conversation_id: str = "default",
    ya_derivo: Callable[[], bool] | None = None,
    catalogo: FuenteCatalogo | None = None,
    fotos: FotosPorColor | None = None,
    enviadas: FotosEnviadas | None = None,
    orders: OrderStore | None = None,
    medidas: MedidasSheet | None = None,
    estados: EstadoStore | None = None,
    trace: Callable[[str, str, str, float], None] | None = None,
) -> Respuesta:
    if orders is not None:
        resuelto = _resolver_borrador(question, conversation_id, orders)
        if resuelto is not None:
            if estados is not None:
                estados.clear(conversation_id)
            return Respuesta(resuelto)
    if es_saludo(question):
        ya_presentado = any(role == "assistant" for role, _ in history)
        return Respuesta(SALUDO_CORTO if ya_presentado else intro_message())
    if provider is not None and catalogo is not None and orders is None and ORDER_PATTERN.search(question):
        return Respuesta(ORDER_REDIRECT.format(owner=owner_number))
    action = triage(question, history, generate)
    if provider is not None:
        action = _catalog_action(action, question, catalogo, orders)
    if action == "clarify":
        return Respuesta(clarify_message())
    if action == "handoff":
        derivo = ya_derivo if ya_derivo is not None else (lambda: False)
        if derivo():
            return Respuesta(HANDOFF_ALREADY_MESSAGE)
        if trace is not None:
            trace("derivar_a_humano", HANDOFF_REASON, HANDOFF_SIGNAL, 0.0)
        return Respuesta(handoff_message(owner_number, question, HANDOFF_REASON))
    if provider is None:
        return Respuesta(answer(question, retriever, k=k, today=today, generate=generate, history=history))
    derivo = ya_derivo if ya_derivo is not None else (lambda: False)
    return _agent_reply(
        question, history, owner_number, retriever, provider, today, k, conversation_id, derivo, catalogo, fotos, enviadas, orders, medidas, estados, trace
    )


def reply(*args, **kwargs) -> Respuesta:
    respuesta = _reply_raw(*args, **kwargs)
    return Respuesta(con_emoji(respuesta.texto), respuesta.medios)

import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response

from modamayor.respuesta import Imagen, Respuesta
from wabot.config import Settings
from wabot.limiter import SlidingWindowLimiter, Verdict
from wabot.store import MessageStore
from modamayor.triage import text_only_message
from wabot.whatsapp import (
    InboundText,
    InboundUnsupported,
    drop_foreign_phone_numbers,
    extract_text_messages,
    extract_unsupported_messages,
    make_graph_image_sender,
    make_graph_sender,
    make_graph_typing_sender,
    verify_signature,
)

log = logging.getLogger("wabot")

def anon(number: str) -> str:
    return hashlib.sha256(number.encode()).hexdigest()[:8]


Sender = Callable[[str, str], Awaitable[None]]
ImageSender = Callable[[str, Imagen], Awaitable[bool]]
TypingSender = Callable[[str], Awaitable[None]]
Sleep = Callable[[float], Awaitable[None]]
Responder = Callable[[str, list[tuple[str, str]], str], Respuesta]

HISTORY_TURNS = 6
MAX_ATTEMPTS = 3
RETENTION_DAYS = 365
MAX_TURNS_PER_SENDER = 200
RECOVERY_WINDOW_SECONDS = 600
RETRY_DELAYS_SECONDS = (2.0, 5.0)
TYPING_REFRESH_SECONDS = 20.0
STALE_ON_ARRIVAL_SECONDS = 300
ANSWER_DEADLINE_SECONDS = 120
RATE_LIMIT_MESSAGES = 5
RATE_LIMIT_WINDOW_SECONDS = 10
RATE_LIMIT_NOTICE = "Estás enviando mensajes muy rápido. Esperá unos segundos y volvé a escribirme."


def create_app(
    settings: Settings | None = None,
    sender: Sender | None = None,
    store: MessageStore | None = None,
    responder: Responder | None = None,
    image_sender: ImageSender | None = None,
    clock: Callable[[], float] = time.time,
    typing_sender: TypingSender | None = None,
    retry_delays: tuple[float, ...] = RETRY_DELAYS_SECONDS,
    sleep: Sleep = asyncio.sleep,
    typing_refresh_seconds: float = TYPING_REFRESH_SECONDS,
) -> FastAPI:
    settings = settings or Settings.from_env()
    store = store or MessageStore(settings.db_path)
    if typing_sender is None:
        if sender is None:
            typing_sender = make_graph_typing_sender(
                settings.access_token, settings.phone_number_id, settings.graph_api_version
            )
        else:
            async def typing_sender(message_id: str) -> None:
                return None
    sender = sender or make_graph_sender(settings.access_token, settings.phone_number_id, settings.graph_api_version)
    image_sender = image_sender or make_graph_image_sender(
        settings.access_token, settings.phone_number_id, settings.graph_api_version
    )
    if responder is None:
        from wabot.orders import OrderStore
        from wabot.rag_responder import build_responder

        responder = build_responder(settings.owner_phone_number, OrderStore(settings.db_path))
    in_flight: set[str] = set()
    chat_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
    limiter = SlidingWindowLimiter(RATE_LIMIT_MESSAGES, RATE_LIMIT_WINDOW_SECONDS, clock)

    def expired(arrived_at: float) -> bool:
        return clock() - arrived_at > ANSWER_DEADLINE_SECONDS

    def discard(message: InboundText) -> None:
        store.record_failure(message.message_id, 1)
        log.warning("discarded past deadline message_id=%s", message.message_id)

    async def attempt_reply(message: InboundText, arrived_at: float) -> Respuesta | None:
        for attempt in range(len(retry_delays) + 1):
            try:
                if expired(arrived_at):
                    discard(message)
                    return None
                history = store.recent(message.sender, HISTORY_TURNS)
                respuesta = await asyncio.to_thread(responder, message.text, history, message.sender)
                if expired(arrived_at):
                    discard(message)
                    return None
                await sender(message.sender, respuesta.texto)
                store.complete(message.message_id, message.sender, message.text, respuesta.texto)
                return respuesta
            except Exception:
                store.record_failure(message.message_id, MAX_ATTEMPTS)
                log.exception("reply failed message_id=%s attempt=%d", message.message_id, attempt + 1)
                if attempt < len(retry_delays):
                    await sleep(retry_delays[attempt])
        return None

    async def send_typing(message_id: str) -> None:
        try:
            await typing_sender(message_id)
        except Exception:
            log.warning("typing indicator raised", exc_info=True)

    async def keep_typing(message_id: str) -> None:
        while True:
            await asyncio.sleep(typing_refresh_seconds)
            await send_typing(message_id)

    async def handle(message: InboundText) -> None:
        if message.message_id in in_flight or store.is_done(message.message_id):
            log.info("duplicate message_id=%s", message.message_id)
            return
        in_flight.add(message.message_id)
        arrived_at = clock()
        try:
            async with chat_locks[message.sender]:
                await send_typing(message.message_id)
                refresher = asyncio.create_task(keep_typing(message.message_id))
                try:
                    respuesta = await attempt_reply(message, arrived_at)
                finally:
                    refresher.cancel()
                if respuesta is None:
                    return
                log.info("replied message_id=%s", message.message_id)
                await send_images(message.sender, respuesta.medios)
        finally:
            in_flight.discard(message.message_id)

    async def send_images(to: str, medios: tuple[Imagen, ...]) -> None:
        for imagen in medios:
            try:
                enviada = await image_sender(to, imagen)
            except Exception:
                log.exception("image send raised")
                continue
            if not enviada:
                log.warning("image not sent")

    async def recover() -> None:
        store.prune(RETENTION_DAYS, MAX_TURNS_PER_SENDER)
        pending = store.pending(RECOVERY_WINDOW_SECONDS / 3600)
        if pending:
            log.info("recovering pending=%d", len(pending))
        await asyncio.gather(*(handle(InboundText(m, w, t)) for m, w, t in pending))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(recover())
        yield
        await task

    app = FastAPI(lifespan=lifespan)

    async def handle_unsupported(message: InboundUnsupported) -> None:
        if not store.claim(message.message_id):
            log.info("duplicate message_id=%s", message.message_id)
            return
        try:
            await sender(message.sender, text_only_message(settings.owner_phone_number))
        except Exception:
            store.release(message.message_id)
            log.exception("unsupported reply failed message_id=%s kind=%s", message.message_id, message.kind)
            return
        log.info("replied unsupported message_id=%s kind=%s", message.message_id, message.kind)

    async def notify_rate_limit(to: str) -> None:
        try:
            await sender(to, RATE_LIMIT_NOTICE)
        except Exception:
            log.exception("rate limit notice failed")

    @app.get("/health")
    async def health() -> Response:
        try:
            await asyncio.to_thread(store.ping)
        except Exception:
            log.exception("health check failed")
            return Response(content='{"status": "unavailable"}', status_code=503, media_type="application/json")
        return Response(content='{"status": "ok"}', media_type="application/json")

    @app.get("/webhook")
    async def verify(
        mode: str | None = Query(None, alias="hub.mode"),
        token: str | None = Query(None, alias="hub.verify_token"),
        challenge: str | None = Query(None, alias="hub.challenge"),
    ) -> Response:
        if mode == "subscribe" and token and hmac.compare_digest(token, settings.verify_token):
            return Response(content=challenge or "", media_type="text/plain")
        raise HTTPException(status_code=403)

    @app.post("/webhook")
    async def receive(request: Request, background: BackgroundTasks) -> Response:
        body = await request.body()
        if not verify_signature(settings.app_secret, body, request.headers.get("X-Hub-Signature-256")):
            raise HTTPException(status_code=403)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            log.warning("invalid json with valid signature")
            return Response(status_code=200)
        payload, foreign = drop_foreign_phone_numbers(payload, settings.phone_number_id)
        if foreign:
            log.warning("dropped events for foreign phone_number_id count=%d", foreign)
        for message in extract_text_messages(payload):
            log.info(
                "inbound type=text message_id=%s ts=%s sender=%s",
                message.message_id,
                None if message.timestamp is None else int(message.timestamp),
                anon(message.sender),
            )
            if message.timestamp is not None and clock() - message.timestamp > STALE_ON_ARRIVAL_SECONDS:
                log.warning("dropped stale message_id=%s", message.message_id)
                continue
            verdict = limiter.check(message.sender)
            if verdict is Verdict.DROP:
                log.warning("rate limited message_id=%s sender=%s", message.message_id, anon(message.sender))
                continue
            if verdict is Verdict.NOTIFY:
                log.warning("rate limited message_id=%s sender=%s", message.message_id, anon(message.sender))
                background.add_task(notify_rate_limit, message.sender)
                continue
            store.enqueue(message.message_id, message.sender, message.text)
            background.add_task(handle, message)
        for unsupported in extract_unsupported_messages(payload):
            log.info("inbound type=%s message_id=%s sender=%s", unsupported.kind, unsupported.message_id, anon(unsupported.sender))
            background.add_task(handle_unsupported, unsupported)
        return Response(status_code=200)

    return app

import asyncio
import hashlib
import hmac
import json
import os
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response

from business.respuesta import Imagen, Respuesta
from wabot.stock import StockSync
from wabot.admin import handle_input
from wabot.config import Settings
from wabot.limiter import SlidingWindowLimiter, Verdict
from wabot.notifier import GraphOwnerSender, Notifier, OwnerSender
from wabot.orders import OrderStore
from wabot.store import MessageStore
from wabot.sweeper import SWEEP_INTERVAL_SECONDS, run_sweeper
from business.tenant import load_tenant
from business.triage import text_only_message
from wabot.audio_fetch import AudioFetcher, make_graph_audio_fetcher
from wabot.transcriber import Transcriber, build_transcriber
from wabot.vocabulario import build_vocabulario
from wabot.whatsapp import (
    InboundAudio,
    InboundText,
    InboundUnsupported,
    drop_foreign_phone_numbers,
    extract_audio_messages,
    extract_button_replies,
    extract_text_messages,
    extract_unsupported_messages,
    make_graph_image_sender,
    make_graph_sender,
    make_graph_typing_sender,
    verify_signature,
)

log = logging.getLogger("wabot")

CLIENT_BUTTONS = {
    "ajustar": "Quiero ajustar el pedido N° {id}",
    "derivar": "Quiero hablar con una persona del local por el pedido N° {id}",
}


def client_button_text(button_id: str) -> str | None:
    action, _, order_id = button_id.partition(":")
    template = CLIENT_BUTTONS.get(action)
    if template is None or not order_id.isdigit():
        return None
    return template.format(id=order_id)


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
    owner_sender: OwnerSender | None = None,
    orders: OrderStore | None = None,
    sweep_interval: float = SWEEP_INTERVAL_SECONDS,
    stock: StockSync | None = None,
    transcriber: Transcriber | None = None,
    audio_fetcher: AudioFetcher | None = None,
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
    transcriber = transcriber or build_transcriber(os.environ, build_vocabulario())
    if transcriber is not None:
        audio_fetcher = audio_fetcher or make_graph_audio_fetcher(settings.access_token, settings.graph_api_version)
    orders = orders or OrderStore(settings.db_path)
    owner_sender = owner_sender or GraphOwnerSender(
        settings.access_token, settings.phone_number_id, settings.graph_api_version
    )
    notifier = Notifier(owner_sender, settings.owner_phone_number, store.last_inbound, clock)
    if responder is None:
        from wabot.rag_responder import build_responder

        responder = build_responder(load_tenant().contacto_phone, orders)
    if stock is None:
        from wabot.stock import build_stock

        stock = build_stock(orders)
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
                await flush_owner_notices(message.sender)
        finally:
            in_flight.discard(message.message_id)

    async def flush_owner_notices(wa_id: str) -> None:
        try:
            pendientes = orders.pendientes_sin_avisar(wa_id)
            for pedido in pendientes:
                if await notifier.notify_owner(pedido, f"+{pedido.wa_id}"):
                    orders.marcar_avisado(pedido.id)
        except Exception:
            log.exception("owner notice flush failed sender=%s", anon(wa_id))

    async def handle_admin(message_id: str, sender_id: str, body: str, from_button: bool) -> None:
        if not store.claim(message_id):
            log.info("duplicate message_id=%s", message_id)
            return
        try:
            reply = await handle_input(body, from_button, orders, notifier, stock)
            if reply is None:
                log.info("ignored admin button message_id=%s", message_id)
            elif reply.buttons:
                await notifier.ask(sender_id, reply.text, list(reply.buttons))
            else:
                await sender(sender_id, reply.text)
        except Exception:
            store.release(message_id)
            log.exception("admin reply failed message_id=%s", message_id)
            return
        log.info("admin handled message_id=%s sender=%s", message_id, anon(sender_id))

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
        sweeper = asyncio.create_task(run_sweeper(orders, notifier, clock, sweep_interval))
        yield
        sweeper.cancel()
        await asyncio.gather(task, sweeper, return_exceptions=True)

    app = FastAPI(lifespan=lifespan)

    async def handle_unsupported(message: InboundUnsupported) -> None:
        if not store.claim(message.message_id):
            log.info("duplicate message_id=%s", message.message_id)
            return
        try:
            await sender(message.sender, text_only_message(load_tenant().contacto_phone))
        except Exception:
            store.release(message.message_id)
            log.exception("unsupported reply failed message_id=%s kind=%s", message.message_id, message.kind)
            return
        log.info("replied unsupported message_id=%s kind=%s", message.message_id, message.kind)

    audio_in_flight: set[str] = set()

    async def transcribe(message: InboundAudio) -> str | None:
        if transcriber is None or audio_fetcher is None:
            return None
        try:
            media = await audio_fetcher(message.media_id)
            if media is None:
                return None
            text = (await transcriber.transcribir(media.data, media.mime)).strip()
        except Exception:
            log.exception("audio transcription failed message_id=%s", message.message_id)
            return None
        return text or None

    async def handle_audio(message: InboundAudio) -> None:
        if message.message_id in audio_in_flight or store.is_done(message.message_id):
            log.info("duplicate audio message_id=%s", message.message_id)
            return
        audio_in_flight.add(message.message_id)
        try:
            await send_typing(message.message_id)
            text = await transcribe(message)
            if text is None:
                await handle_unsupported(InboundUnsupported(message.message_id, message.sender, "audio"))
                return
            log.info("audio transcribed message_id=%s chars=%d", message.message_id, len(text))
            if message.sender in settings.admin_phone_numbers:
                await handle_admin(message.message_id, message.sender, text, False)
                return
            verdict = limiter.check(message.sender)
            if verdict is Verdict.DROP:
                return
            if verdict is Verdict.NOTIFY:
                await notify_rate_limit(message.sender)
                return
            store.enqueue(message.message_id, message.sender, text)
            await handle(InboundText(message.message_id, message.sender, text, message.timestamp))
        finally:
            audio_in_flight.discard(message.message_id)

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
            store.touch_inbound(message.sender, clock() if message.timestamp is None else message.timestamp)
            if message.sender in settings.admin_phone_numbers:
                background.add_task(handle_admin, message.message_id, message.sender, message.text, False)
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
        for tap in extract_button_replies(payload):
            log.info("inbound type=button message_id=%s sender=%s", tap.message_id, anon(tap.sender))
            store.touch_inbound(tap.sender, clock() if tap.timestamp is None else tap.timestamp)
            if tap.sender not in settings.admin_phone_numbers:
                text = client_button_text(tap.button_id)
                if text is None:
                    log.warning("ignored non-admin button message_id=%s sender=%s", tap.message_id, anon(tap.sender))
                    continue
                synthetic = InboundText(tap.message_id, tap.sender, text, tap.timestamp)
                store.enqueue(synthetic.message_id, synthetic.sender, synthetic.text)
                background.add_task(handle, synthetic)
                continue
            background.add_task(handle_admin, tap.message_id, tap.sender, tap.button_id, True)
        for audio in extract_audio_messages(payload):
            log.info("inbound type=audio message_id=%s sender=%s", audio.message_id, anon(audio.sender))
            if audio.timestamp is not None and clock() - audio.timestamp > STALE_ON_ARRIVAL_SECONDS:
                log.warning("dropped stale message_id=%s", audio.message_id)
                continue
            store.touch_inbound(audio.sender, clock() if audio.timestamp is None else audio.timestamp)
            background.add_task(handle_audio, audio)
        for unsupported in extract_unsupported_messages(payload):
            log.info("inbound type=%s message_id=%s sender=%s", unsupported.kind, unsupported.message_id, anon(unsupported.sender))
            background.add_task(handle_unsupported, unsupported)
        return Response(status_code=200)

    return app

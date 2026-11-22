import hashlib
import hmac
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from business.respuesta import Imagen
from wabot.media_fetch import Descargada, fetch_image

log = logging.getLogger("wabot")

MEDIA_CACHE_SECONDS = 25 * 24 * 3600


@dataclass(frozen=True)
class InboundText:
    message_id: str
    sender: str
    text: str
    timestamp: float | None = None


@dataclass(frozen=True)
class InboundUnsupported:
    message_id: str
    sender: str
    kind: str


@dataclass(frozen=True)
class InboundButtonReply:
    message_id: str
    sender: str
    button_id: str
    timestamp: float | None = None


@dataclass(frozen=True)
class InboundAudio:
    message_id: str
    sender: str
    media_id: str
    mime: str
    timestamp: float | None = None


UNSUPPORTED_REPLY_KINDS = frozenset({"image", "video", "document"})


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def _parse_timestamp(raw: object) -> float | None:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def drop_foreign_phone_numbers(payload: dict, phone_number_id: str) -> tuple[dict, int]:
    dropped = 0
    entries = []
    for entry in payload.get("entry", []) or []:
        changes = []
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            origin = (value.get("metadata") or {}).get("phone_number_id")
            if origin is not None and origin != phone_number_id:
                dropped += 1
                continue
            changes.append(change)
        entries.append({**entry, "changes": changes})
    return {**payload, "entry": entries}, dropped


def extract_text_messages(payload: dict) -> list[InboundText]:
    found: list[InboundText] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                if message.get("type") != "text":
                    continue
                body = (message.get("text") or {}).get("body")
                message_id = message.get("id")
                sender = message.get("from")
                if body and message_id and sender:
                    found.append(
                        InboundText(
                            message_id=message_id,
                            sender=sender,
                            text=body,
                            timestamp=_parse_timestamp(message.get("timestamp")),
                        )
                    )
    return found


def extract_button_replies(payload: dict) -> list[InboundButtonReply]:
    found: list[InboundButtonReply] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                kind = message.get("type")
                if kind == "interactive":
                    interactive = message.get("interactive") or {}
                    if interactive.get("type") != "button_reply":
                        continue
                    button_id = (interactive.get("button_reply") or {}).get("id")
                elif kind == "button":
                    button_id = (message.get("button") or {}).get("payload")
                else:
                    continue
                message_id = message.get("id")
                sender = message.get("from")
                if button_id and message_id and sender:
                    found.append(
                        InboundButtonReply(
                            message_id=message_id,
                            sender=sender,
                            button_id=button_id,
                            timestamp=_parse_timestamp(message.get("timestamp")),
                        )
                    )
    return found


def extract_unsupported_messages(payload: dict) -> list[InboundUnsupported]:
    found: list[InboundUnsupported] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                kind = message.get("type")
                message_id = message.get("id")
                sender = message.get("from")
                if kind in UNSUPPORTED_REPLY_KINDS and message_id and sender:
                    found.append(InboundUnsupported(message_id=message_id, sender=sender, kind=kind))
    return found


def extract_audio_messages(payload: dict) -> list[InboundAudio]:
    found: list[InboundAudio] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                if message.get("type") != "audio":
                    continue
                audio = message.get("audio") or {}
                message_id, sender, media_id = message.get("id"), message.get("from"), audio.get("id")
                if message_id and sender and media_id:
                    found.append(
                        InboundAudio(message_id, sender, media_id, audio.get("mime_type", ""), _parse_timestamp(message.get("timestamp")))
                    )
    return found


def normalize_recipient(number: str) -> str:
    if number.startswith("549") and len(number) == 13:
        return "54" + number[3:]
    return number


def make_graph_sender(access_token: str, phone_number_id: str, api_version: str):
    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {access_token}"}

    async def send_text(to: str, text: str) -> None:
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": normalize_recipient(to),
            "type": "text",
            "text": {"body": text},
        }
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, headers=headers, json=body)
            if response.is_error:
                log.error("graph send failed status=%s body=%s", response.status_code, response.text[:500])
            response.raise_for_status()

    return send_text


def make_graph_typing_sender(
    access_token: str,
    phone_number_id: str,
    api_version: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Callable[[str], Awaitable[None]]:
    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {access_token}"}

    async def send_typing(message_id: str) -> None:
        body = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        }
        try:
            async with httpx.AsyncClient(timeout=5, transport=transport) as client:
                response = await client.post(url, headers=headers, json=body)
                if response.is_error:
                    log.warning("graph typing failed status=%s body=%s", response.status_code, response.text[:200])
        except Exception:
            log.warning("typing indicator failed", exc_info=True)

    return send_typing


def make_graph_image_sender(
    access_token: str,
    phone_number_id: str,
    api_version: str,
    fetch: Callable[[str], Awaitable[Descargada | None]] = fetch_image,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[str, Imagen], Awaitable[bool]]:
    base = f"https://graph.facebook.com/{api_version}/{phone_number_id}"
    headers = {"Authorization": f"Bearer {access_token}"}
    cache: dict[str, tuple[str, float]] = {}

    async def media_id(client: httpx.AsyncClient, url: str) -> str | None:
        cached = cache.get(url)
        if cached is not None and clock() < cached[1]:
            return cached[0]
        descargada = await fetch(url)
        if descargada is None:
            return None
        response = await client.post(
            f"{base}/media",
            headers=headers,
            data={"messaging_product": "whatsapp", "type": descargada.mime},
            files={"file": ("foto", descargada.data, descargada.mime)},
        )
        if response.is_error:
            log.error("graph media upload failed status=%s body=%s", response.status_code, response.text[:500])
            return None
        uploaded = response.json().get("id")
        if not uploaded:
            return None
        cache[url] = (uploaded, clock() + MEDIA_CACHE_SECONDS)
        return uploaded

    async def send_image(to: str, imagen: Imagen) -> bool:
        try:
            async with httpx.AsyncClient(timeout=20, transport=transport) as client:
                uploaded = await media_id(client, imagen.url)
                if uploaded is None:
                    return False
                body = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": normalize_recipient(to),
                    "type": "image",
                    "image": {"id": uploaded, "caption": imagen.caption},
                }
                response = await client.post(f"{base}/messages", headers=headers, json=body)
                if response.is_error:
                    log.error("graph image send failed status=%s body=%s", response.status_code, response.text[:500])
                    return False
                return True
        except Exception:
            log.warning("image send failed", exc_info=True)
            return False

    return send_image


def _graph_post(
    access_token: str,
    phone_number_id: str,
    api_version: str,
    transport: httpx.AsyncBaseTransport | None,
) -> Callable[[dict], Awaitable[None]]:
    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {access_token}"}

    async def post(body: dict) -> None:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            response = await client.post(url, headers=headers, json=body)
            if response.is_error:
                log.error("graph send failed status=%s body=%s", response.status_code, response.text[:500])
            response.raise_for_status()

    return post


def make_graph_interactive_sender(
    access_token: str,
    phone_number_id: str,
    api_version: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Callable[[str, str, list[tuple[str, str]]], Awaitable[None]]:
    post = _graph_post(access_token, phone_number_id, api_version, transport)

    async def send_buttons(to: str, body: str, buttons: list[tuple[str, str]]) -> None:
        if not 1 <= len(buttons) <= 3:
            raise ValueError("interactive messages take 1 to 3 buttons")
        if any(len(title) > 20 for _, title in buttons):
            raise ValueError("button titles take at most 20 characters")
        await post(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": normalize_recipient(to),
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": body},
                    "action": {
                        "buttons": [{"type": "reply", "reply": {"id": i, "title": t}} for i, t in buttons]
                    },
                },
            }
        )

    return send_buttons


def make_graph_template_sender(
    access_token: str,
    phone_number_id: str,
    api_version: str,
    transport: httpx.AsyncBaseTransport | None = None,
    language: str = "es_AR",
) -> Callable[[str, str, list[str], list[str]], Awaitable[None]]:
    post = _graph_post(access_token, phone_number_id, api_version, transport)

    async def send_template(to: str, name: str, params: list[str], button_payloads: list[str]) -> None:
        components: list[dict] = []
        if params:
            components.append({"type": "body", "parameters": [{"type": "text", "text": p} for p in params]})
        for index, payload in enumerate(button_payloads):
            components.append(
                {
                    "type": "button",
                    "sub_type": "quick_reply",
                    "index": str(index),
                    "parameters": [{"type": "payload", "payload": payload}],
                }
            )
        await post(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": normalize_recipient(to),
                "type": "template",
                "template": {"name": name, "language": {"code": language}, "components": components},
            }
        )

    return send_template

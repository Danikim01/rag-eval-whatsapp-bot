import logging
from collections.abc import Awaitable, Callable

import httpx

from wabot.media_fetch import Descargada

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 16 * 1024 * 1024
TIMEOUT_SECONDS = 20

AudioFetcher = Callable[[str], Awaitable[Descargada | None]]


async def _leer_limitado(response: httpx.Response) -> bytes | None:
    buffer = bytearray()
    async for chunk in response.aiter_bytes():
        buffer.extend(chunk)
        if len(buffer) > MAX_AUDIO_BYTES:
            return None
    return bytes(buffer)


def make_graph_audio_fetcher(access_token: str, api_version: str, client: httpx.AsyncClient | None = None) -> AudioFetcher:
    headers = {"Authorization": f"Bearer {access_token}"}

    async def _fetch(http: httpx.AsyncClient, media_id: str) -> Descargada | None:
        meta = await http.get(f"https://graph.facebook.com/{api_version}/{media_id}", headers=headers)
        meta.raise_for_status()
        info = meta.json()
        url = info.get("url", "")
        mime = (info.get("mime_type") or "").split(";")[0].strip().lower()
        if not url.startswith("https://") or not mime.startswith("audio/"):
            return None
        async with http.stream("GET", url, headers=headers) as response:
            response.raise_for_status()
            data = await _leer_limitado(response)
        if not data:
            return None
        return Descargada(data, mime)

    async def fetch(media_id: str) -> Descargada | None:
        try:
            if client is not None:
                return await _fetch(client, media_id)
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
                return await _fetch(http, media_id)
        except Exception:
            log.exception("audio download failed media_id=%s", media_id)
            return None

    return fetch

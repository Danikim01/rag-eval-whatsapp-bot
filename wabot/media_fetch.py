import asyncio
import ipaddress
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

log = logging.getLogger("wabot")

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 10
_MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}
_DRIVE_FILE = re.compile(r"^https://drive\.google\.com/file/d/([\w-]+)")
_DRIVE_ID = re.compile(r"^https://drive\.google\.com/(?:open|uc)\?(?:.*&)?id=([\w-]+)")

Resolver = Callable[[str], Awaitable[list[str]]]


@dataclass(frozen=True)
class Descargada:
    data: bytes
    mime: str


def resolver_drive_url(url: str) -> str:
    for patron in (_DRIVE_FILE, _DRIVE_ID):
        coincide = patron.match(url)
        if coincide:
            return f"https://lh3.googleusercontent.com/d/{coincide.group(1)}"
    return url


async def resolver_default(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def _es_publica(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_global
    except ValueError:
        return False


async def _host_permitido(url: str, resolver: Resolver) -> bool:
    partes = urlparse(url)
    if partes.scheme != "https" or not partes.hostname:
        return False
    try:
        ips = [partes.hostname] if _es_ip(partes.hostname) else await resolver(partes.hostname)
    except OSError:
        return False
    return bool(ips) and all(_es_publica(ip) for ip in ips)


def _es_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def _leer_limitado(response: httpx.Response) -> bytes | None:
    buffer = bytearray()
    async for chunk in response.aiter_bytes():
        buffer.extend(chunk)
        if len(buffer) > MAX_BYTES:
            return None
    return bytes(buffer)


async def _descargar(url: str, client: httpx.AsyncClient, resolver: Resolver) -> Descargada | None:
    actual = resolver_drive_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        if not await _host_permitido(actual, resolver):
            log.warning("media url rejected host=%s", urlparse(actual).hostname)
            return None
        async with client.stream("GET", actual, follow_redirects=False) as response:
            if response.is_redirect:
                destino = response.headers.get("location")
                if not destino:
                    return None
                actual = urljoin(actual, destino)
                continue
            if response.status_code != 200:
                return None
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if mime not in _MAGIC:
                return None
            data = await _leer_limitado(response)
        if data is None or not data.startswith(_MAGIC[mime]):
            return None
        return Descargada(data, mime)
    return None


async def fetch_image(
    url: str,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver = resolver_default,
) -> Descargada | None:
    try:
        if client is not None:
            return await _descargar(url, client, resolver)
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as propio:
            return await _descargar(url, propio, resolver)
    except Exception:
        log.warning("media fetch failed", exc_info=True)
        return None

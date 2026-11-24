import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

from wabot.notifier import Notifier
from wabot.admin import CLIENT_NAME, DEFAULT_REASON
from wabot.orders import REASON_WAIT_SECONDS, OrderStore
from wabot.timing import env_seconds

log = logging.getLogger("wabot")

SWEEP_INTERVAL_SECONDS = env_seconds("SWEEP_INTERVAL_SECONDS", 60.0)
EXPIRY_REASON = "No recibimos la confirmación del local a tiempo"


async def sweep(orders: OrderStore, notifier: Notifier, clock: Callable[[], float]) -> None:
    ahora = clock()
    for pedido in orders.por_vencer(ahora):
        if not orders.vencer(pedido.id):
            continue
        log.info("order expired order_id=%s", pedido.id)
        await notifier.notify_client(pedido, False, EXPIRY_REASON, CLIENT_NAME)
    for pedido in orders.motivos_vencidos(ahora, REASON_WAIT_SECONDS):
        if not orders.rechazar(pedido.id):
            continue
        log.info("order rejected by reason timeout order_id=%s", pedido.id)
        await notifier.notify_client(pedido, False, DEFAULT_REASON, CLIENT_NAME)
    for pedido in orders.por_recordar(ahora):
        if await notifier.notify_owner(pedido, f"+{pedido.wa_id}", recordatorio=True):
            orders.marcar_recordado(pedido.id, ahora)
            log.info("owner reminded order_id=%s", pedido.id)


async def run_sweeper(
    orders: OrderStore,
    notifier: Notifier,
    clock: Callable[[], float],
    interval: float = SWEEP_INTERVAL_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    while True:
        try:
            await sweep(orders, notifier, clock)
        except Exception:
            log.exception("sweep failed")
        await sleep(interval)


PRUNE_INTERVAL_SECONDS = env_seconds("PRUNE_INTERVAL_SECONDS", 6 * 3600.0)


async def run_pruner(
    store: "Prunable",
    retention_days: int,
    max_turns_per_sender: int,
    interval: float = PRUNE_INTERVAL_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    while True:
        try:
            await asyncio.to_thread(store.prune, retention_days, max_turns_per_sender)
        except Exception:
            log.exception("prune failed")
        await sleep(interval)


class Prunable(Protocol):
    def prune(self, retention_days: int, max_turns_per_sender: int) -> None: ...

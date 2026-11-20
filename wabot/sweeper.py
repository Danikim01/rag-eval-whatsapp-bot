import asyncio
import logging
from collections.abc import Awaitable, Callable

from wabot.notifier import Notifier
from wabot.orders import OrderStore
from wabot.timing import env_seconds

log = logging.getLogger("wabot")

SWEEP_INTERVAL_SECONDS = env_seconds("SWEEP_INTERVAL_SECONDS", 60.0)
EXPIRY_REASON = "No recibimos la confirmación del local a tiempo"
CLIENT_NAME = "cliente"


async def sweep(orders: OrderStore, notifier: Notifier, clock: Callable[[], float]) -> None:
    ahora = clock()
    for pedido in orders.por_vencer(ahora):
        if not orders.vencer(pedido.id):
            continue
        log.info("order expired order_id=%s", pedido.id)
        await notifier.notify_client(pedido, False, EXPIRY_REASON, CLIENT_NAME)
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

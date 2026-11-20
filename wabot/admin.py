import asyncio
import re
from dataclasses import dataclass

from wabot.notifier import Notifier
from wabot.orders import OrderStore
from wabot.stock import StockSync

HELP_TEXT = "Comandos: aprobar N / rechazar N [motivo]. También podés usar los botones del aviso del pedido."
DEFAULT_REASON = "No pudimos confirmar el pedido con el stock disponible"
CLIENT_NAME = "cliente"

_PATTERN = re.compile(r"^\s*(aprobar|rechazar)[\s:]+(\d+)\b\s*(.*)$", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class Command:
    action: str
    order_id: int
    reason: str


def parse_command(text: str) -> Command | None:
    match = _PATTERN.match(text)
    if not match:
        return None
    return Command(match.group(1).lower(), int(match.group(2)), match.group(3).strip())


async def handle_command(
    command: Command, orders: OrderStore, notifier: Notifier, stock: StockSync | None = None
) -> str:
    pedido = orders.get(command.order_id)
    if pedido is None:
        return f"No existe el pedido {command.order_id}."
    if pedido.estado not in ("pendiente",):
        if pedido.estado == "borrador":
            return f"El pedido {pedido.id} todavía es un borrador del cliente."
        return f"Pedido {pedido.id} ya resuelto ({pedido.estado})."
    aprobado = command.action == "aprobar"
    changed = orders.aprobar(pedido.id) if aprobado else orders.rechazar(pedido.id)
    if not changed:
        actual = orders.get(pedido.id)
        return f"Pedido {pedido.id} ya resuelto ({actual.estado if actual else 'desconocido'})."
    stock_note = await asyncio.to_thread(stock.aplicar, pedido) if stock is not None and aprobado else ""
    reason = command.reason or DEFAULT_REASON
    sent = await notifier.notify_client(pedido, aprobado, "" if aprobado else reason, CLIENT_NAME)
    verb = "aprobado" if aprobado else "rechazado"
    if sent:
        base = f"Pedido {pedido.id} {verb}. Le avisé al cliente."
    else:
        base = f"Pedido {pedido.id} {verb}, pero no se pudo avisar al cliente."
    return f"{base} {stock_note}" if stock_note else base

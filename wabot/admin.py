import asyncio
import re
from dataclasses import dataclass

from wabot.notifier import Notifier
from wabot.orders import OrderStore
from wabot.stock import StockSync

HELP_TEXT = (
    "Comandos: aprobar N / rechazar N [motivo]. "
    "También podés usar los botones del aviso del pedido."
)
DEFAULT_REASON = "No pudimos confirmar el pedido con el stock disponible"
CLIENT_NAME = "cliente"

_PATTERN = re.compile(r"^\s*(aprobar|rechazar|sinmotivo|rechazo_si|rechazo_no)[\s:]+(\d+)\b\s*(.*)$", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class Reply:
    text: str
    buttons: tuple[tuple[str, str], ...] = ()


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


async def handle_input(
    text: str, from_button: bool, orders: OrderStore, notifier: Notifier, stock: StockSync | None = None
) -> Reply | None:
    command = parse_command(text)
    if command is not None:
        return await _handle_parsed(command, from_button, orders, notifier, stock)
    if from_button:
        return None
    reason = text.strip()
    waiting = orders.esperando_motivo()
    if waiting and reason:
        rejection = Command("rechazar", waiting[0].id, reason)
        return Reply(await handle_command(rejection, orders, notifier, stock))
    pendientes = orders.pendientes()
    if len(pendientes) == 1 and reason:
        pedido = pendientes[0]
        orders.proponer_motivo(pedido.id, reason)
        return Reply(
            f"¿Querés rechazar el pedido {pedido.id} con este motivo?\n\n{reason}",
            ((f"rechazo_si:{pedido.id}", "Sí"), (f"rechazo_no:{pedido.id}", "No")),
        )
    return Reply(HELP_TEXT)


async def _handle_parsed(
    command: Command, from_button: bool, orders: OrderStore, notifier: Notifier, stock: StockSync | None
) -> Reply:
    action = command.action
    if action == "rechazar" and from_button and not command.reason:
        if orders.esperar_motivo(command.order_id):
            return Reply(
                "¿Querés agregarle un motivo para el cliente? Escribilo ahora, o tocá 'Sin motivo'.",
                ((f"sinmotivo:{command.order_id}", "Sin motivo"),),
            )
    elif action == "sinmotivo":
        command = Command("rechazar", command.order_id, "")
    elif action == "rechazo_si":
        command = Command("rechazar", command.order_id, orders.motivo_propuesto(command.order_id) or "")
    elif action == "rechazo_no":
        orders.descartar_motivo_propuesto(command.order_id)
        return Reply(f"Listo, no rechacé el pedido {command.order_id}.")
    return Reply(await handle_command(command, orders, notifier, stock))

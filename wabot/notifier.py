from collections.abc import Callable
import logging
import re
from typing import Protocol

from wabot.orders import Pedido, PedidoItem

log = logging.getLogger("wabot")

WINDOW_SECONDS = 24 * 3600


class OwnerSender(Protocol):
    async def text(self, to: str, body: str) -> None: ...

    async def buttons(self, to: str, body: str, buttons: list[tuple[str, str]]) -> None: ...

    async def template(self, to: str, name: str, params: list[str], button_payloads: list[str]) -> None: ...


def format_total(total: int) -> str:
    return f"{total:,}".replace(",", ".")


def _num_talle(talle: str) -> int | None:
    m = re.fullmatch(r"\s*(?:talle\s*)?t?\s*(\d+)\s*", talle, re.IGNORECASE)
    return int(m.group(1)) if m else None


def _talles_agrupados(items: list[PedidoItem]) -> str:
    if len(items) == 1:
        i = items[0]
        return f"{i.talle} x{i.cantidad}".strip()
    nums = [_num_talle(i.talle) for i in items]
    mismas = len({i.cantidad for i in items}) == 1
    if mismas and len(items) > 2 and None not in nums and nums == list(range(nums[0], nums[0] + len(nums))):
        return f"T{nums[0]} a T{nums[-1]}, {items[0].cantidad} de cada uno"
    return ", ".join(f"{i.talle} x{i.cantidad}" for i in items)


def _grupos(items: list[PedidoItem]) -> list[tuple[str, list[PedidoItem]]]:
    grupos: dict[str, list[PedidoItem]] = {}
    for i in items:
        grupos.setdefault(" ".join(p for p in (i.modelo, i.color) if p), []).append(i)
    return list(grupos.items())


def format_detail(items: list[PedidoItem], multilinea: bool = False) -> str:
    if multilinea:
        lineas = [f"• {nombre}\n   {_talles_agrupados(propios)}" for nombre, propios in _grupos(items)]
        return "\n".join(lineas) + f"\nUnidades: {sum(i.cantidad for i in items)}"
    return "; ".join(f"{nombre} {_talles_agrupados(propios)}" for nombre, propios in _grupos(items))


class Notifier:
    def __init__(
        self,
        sender: OwnerSender,
        owner: str,
        last_inbound: Callable[[str], float | None],
        clock: Callable[[], float],
    ):
        self._sender = sender
        self._owner = owner
        self._last_inbound = last_inbound
        self._clock = clock

    def _in_window(self, wa_id: str) -> bool:
        seen = self._last_inbound(wa_id)
        return seen is not None and self._clock() - seen <= WINDOW_SECONDS

    async def alert_owner(self, text: str) -> bool:
        if not self._in_window(self._owner):
            log.warning("owner alert not sent, outside 24h window: %s", text)
            return False
        try:
            await self._sender.text(self._owner, text)
            return True
        except Exception:
            log.exception("owner alert failed")
            return False

    async def notify_owner(self, pedido: Pedido, client_label: str, recordatorio: bool = False) -> bool:
        detail = format_detail(pedido.items)
        total = format_total(pedido.total)
        try:
            if self._in_window(self._owner):
                body = (
                    f"{'Recordatorio: pedido sin resolver' if recordatorio else 'Pedido nuevo para aprobar'}\n\nPedido N° {pedido.id}\nCliente: {client_label}\n\n"
                    f"Detalle:\n{format_detail(pedido.items, multilinea=True)}\n\nTotal: ${total}\n\n"
                    f"También podés responder: aprobar {pedido.id} / rechazar {pedido.id} [motivo]"
                )
                await self._sender.buttons(
                    self._owner,
                    body,
                    [(f"aprobar:{pedido.id}", "Aprobar"), (f"rechazar:{pedido.id}", "Rechazar")],
                )
            else:
                await self._sender.template(
                    self._owner,
                    "borrador_pendiente",
                    [str(pedido.id), client_label, detail, total],
                    [f"aprobar:{pedido.id}", f"rechazar:{pedido.id}"],
                )
        except Exception:
            log.exception("owner notice failed order_id=%s", pedido.id)
            return False
        return True

    async def ask(self, to: str, body: str, buttons: list[tuple[str, str]]) -> None:
        await self._sender.buttons(to, body, buttons)

    async def notify_client(self, pedido: Pedido, aprobado: bool, reason: str, name: str) -> bool:
        detail = format_detail(pedido.items)
        total = format_total(pedido.total)
        try:
            if self._in_window(pedido.wa_id):
                if aprobado:
                    body = (
                        f"¡Buenas noticias! Confirmamos tu pedido N° {pedido.id}.\n\nDetalle:\n{format_detail(pedido.items, multilinea=True)}\n\n"
                        f"Total: ${total}\n\nEn breve te escribimos por acá para coordinar el pago y el envío. ¡Gracias por tu compra!"
                    )
                    await self._sender.text(pedido.wa_id, body)
                else:
                    body = (
                        f"Te escribimos por tu pedido N° {pedido.id}: lamentablemente no pudimos confirmarlo.\n\nMotivo: {reason}\n\n"
                        "Si querés, lo ajustamos juntos o te comunico con una persona del local."
                    )
                    await self._sender.buttons(
                        pedido.wa_id,
                        body,
                        [(f"ajustar:{pedido.id}", "Ajustar el pedido"), (f"derivar:{pedido.id}", "Hablar con el local")],
                    )
            elif aprobado:
                await self._sender.template(
                    pedido.wa_id, "pedido_aprobado", [str(pedido.id), detail, total], []
                )
            else:
                await self._sender.template(
                    pedido.wa_id, "pedido_no_confirmado", [str(pedido.id), reason], [f"ajustar:{pedido.id}", f"derivar:{pedido.id}"]
                )
        except Exception:
            log.exception("client notice failed order_id=%s", pedido.id)
            return False
        return True


class GraphOwnerSender:
    def __init__(self, access_token: str, phone_number_id: str, api_version: str):
        from wabot.whatsapp import make_graph_interactive_sender, make_graph_sender, make_graph_template_sender

        self._text = make_graph_sender(access_token, phone_number_id, api_version)
        self._buttons = make_graph_interactive_sender(access_token, phone_number_id, api_version)
        self._template = make_graph_template_sender(access_token, phone_number_id, api_version)

    async def text(self, to: str, body: str) -> None:
        await self._text(to, body)

    async def buttons(self, to: str, body: str, buttons: list[tuple[str, str]]) -> None:
        await self._buttons(to, body, buttons)

    async def template(self, to: str, name: str, params: list[str], button_payloads: list[str]) -> None:
        await self._template(to, name, params, button_payloads)

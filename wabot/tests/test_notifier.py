import asyncio

import pytest

from wabot.notifier import Notifier, format_detail, format_total
from wabot.orders import Pedido, PedidoItem

OWNER = "5491125255035"
NOW = 1_000_000.0


class FakeSender:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls: list[tuple] = []

    async def text(self, to, body):
        self._record(("text", to, body))

    async def buttons(self, to, body, buttons):
        self._record(("buttons", to, body, buttons))

    async def template(self, to, name, params, button_payloads):
        self._record(("template", to, name, params, button_payloads))

    def _record(self, call):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append(call)


def pedido(id=12, total=185400):
    items = [
        PedidoItem(modelo="Remera lisa negra curva", color="", talle="S-XL", cantidad=2, precio=1000),
        PedidoItem(modelo="Jean mom", color="azul", talle="T38", cantidad=5, precio=2000),
    ]
    return Pedido(id, "5491100000000", items, total, "pendiente", None, 0.0, None, None)


def notifier(sender, owner_seen, client_seen=None):
    seen = {OWNER: owner_seen, "5491100000000": client_seen}
    return Notifier(sender, OWNER, lambda wa: seen.get(wa), lambda: NOW)


def test_format_total_uses_dots():
    assert format_total(185400) == "185.400"
    assert format_total(950) == "950"
    assert format_total(1234567) == "1.234.567"


def test_format_detail_joins_items():
    assert format_detail(pedido().items) == "Remera lisa negra curva S-XL x2; Jean mom azul T38 x5"


def test_owner_in_window_gets_buttons_with_text_fallback():
    sender = FakeSender()
    assert asyncio.run(notifier(sender, NOW - 3600).notify_owner(pedido(), "Ana")) is True
    kind, to, body, buttons = sender.calls[0]
    assert kind == "buttons" and to == OWNER
    assert buttons == [("aprobar:12", "Aprobar"), ("rechazar:12", "Rechazar")]
    assert "12" in body and "185.400" in body and "aprobar 12" in body and "rechazar 12" in body


@pytest.mark.parametrize("seen", [None, NOW - 24 * 3600 - 1])
def test_owner_outside_window_gets_template(seen):
    sender = FakeSender()
    assert asyncio.run(notifier(sender, seen).notify_owner(pedido(), "Ana")) is True
    kind, to, name, params, payloads = sender.calls[0]
    assert (kind, to, name) == ("template", OWNER, "borrador_pendiente")
    assert params == ["12", "Ana", "Remera lisa negra curva S-XL x2; Jean mom azul T38 x5", "185.400"]
    assert payloads == ["aprobar:12", "rechazar:12"]


def test_owner_send_failure_returns_false():
    assert asyncio.run(notifier(FakeSender(fail=True), NOW).notify_owner(pedido(), "Ana")) is False


def test_client_approved_in_window_is_text():
    sender = FakeSender()
    assert asyncio.run(notifier(sender, None, NOW - 10).notify_client(pedido(), True, "", "Ana")) is True
    kind, to, body = sender.calls[0]
    assert kind == "text" and to == "5491100000000" and "12" in body and "185.400" in body


def test_client_approved_outside_window_is_template():
    sender = FakeSender()
    asyncio.run(notifier(sender, None, None).notify_client(pedido(), True, "", "Ana"))
    kind, to, name, params, payloads = sender.calls[0]
    assert name == "pedido_aprobado"
    assert params == ["12", "Remera lisa negra curva S-XL x2; Jean mom azul T38 x5", "185.400"]
    assert payloads == []


def test_client_rejected_outside_window_is_template_with_reason():
    sender = FakeSender()
    asyncio.run(notifier(sender, None, None).notify_client(pedido(), False, "sin stock", "Ana"))
    kind, to, name, params, payloads = sender.calls[0]
    assert name == "pedido_no_confirmado"
    assert params == ["12", "sin stock"]
    assert payloads == ["ajustar:12", "derivar:12"]


def test_client_rejected_in_window_has_adjust_and_handoff_buttons():
    sender = FakeSender()
    asyncio.run(notifier(sender, None, NOW - 5).notify_client(pedido(), False, "sin stock", "Ana"))
    kind, to, body, buttons = sender.calls[0]
    assert kind == "buttons" and to == "5491100000000" and "sin stock" in body
    assert buttons == [("ajustar:12", "Ajustar el pedido"), ("derivar:12", "Hablar con el local")]


def test_client_send_failure_returns_false():
    assert asyncio.run(notifier(FakeSender(fail=True), None, None).notify_client(pedido(), True, "", "Ana")) is False


def _it(modelo, color, talle, cantidad):
    from wabot.orders import PedidoItem

    return PedidoItem(modelo=modelo, color=color, talle=talle, cantidad=cantidad, precio=1000)


def test_format_detail_multilinea_agrupa_curvas_por_modelo():
    items = [_it("Pollera mini bengalina", "negro", f"T{n}", 2) for n in range(1, 7)]
    items += [_it("Pollera tubo bengalina", "marino", f"T{n}", 1) for n in range(1, 7)]
    out = format_detail(items, multilinea=True)
    assert out == (
        "• Pollera mini bengalina negro\n   T1 a T6, 2 de cada uno\n"
        "• Pollera tubo bengalina marino\n   T1 a T6, 1 de cada uno\n"
        "Unidades: 18"
    )


def test_format_detail_plano_agrupa_y_no_tiene_saltos_de_linea():
    items = [_it("Pollera mini", "negro", "T1", 2), _it("Pollera mini", "negro", "T3", 1)]
    out = format_detail(items)
    assert out == "Pollera mini negro T1 x2, T3 x1"
    assert "\n" not in out

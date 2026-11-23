import asyncio

import pytest

from wabot.admin import HELP_TEXT, Command, handle_command, parse_command
from wabot.notifier import Notifier
from wabot.orders import OrderStore, PedidoItem
from wabot.tests.test_notifier import FakeSender

WA = "5491100000000"


@pytest.mark.parametrize("text,expected", [
    ("aprobar 12", Command("aprobar", 12, "")),
    ("  Aprobar 12 ", Command("aprobar", 12, "")),
    ("rechazar 12", Command("rechazar", 12, "")),
    ("Rechazar 12 sin stock del talle M", Command("rechazar", 12, "sin stock del talle M")),
    ("aprobar:12", Command("aprobar", 12, "")),
    ("rechazar:7", Command("rechazar", 7, "")),
])
def test_parse_valid(text, expected):
    assert parse_command(text) == expected


@pytest.mark.parametrize("text", ["hola", "", "aprobar", "aprobar abc", "aprobá 12", "aprobar -3"])
def test_parse_invalid_is_none(text):
    assert parse_command(text) is None


@pytest.fixture
def orders(tmp_path):
    return OrderStore(str(tmp_path / "o.db"))


@pytest.fixture
def pendiente(orders):
    p = orders.crear_borrador(WA, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    orders.confirmar(p.id)
    return p


def run(orders, command, sender):
    notifier = Notifier(sender, "5491125255035", lambda wa: None, lambda: 0.0)
    return asyncio.run(handle_command(command, orders, notifier))


def test_aprobar_transitions_and_notifies_client(orders, pendiente):
    sender = FakeSender()
    out = run(orders, Command("aprobar", pendiente.id, ""), sender)
    assert orders.get(pendiente.id).estado == "aprobado"
    assert sender.calls[0][:3] == ("template", WA, "pedido_aprobado")
    assert str(pendiente.id) in out and "aprob" in out.lower()


def test_rechazar_uses_reason(orders, pendiente):
    sender = FakeSender()
    run(orders, Command("rechazar", pendiente.id, "sin stock"), sender)
    assert orders.get(pendiente.id).estado == "rechazado"
    assert sender.calls[0][2] == "pedido_no_confirmado"
    assert sender.calls[0][3][1] == "sin stock"


def test_rechazar_without_reason_has_default(orders, pendiente):
    sender = FakeSender()
    run(orders, Command("rechazar", pendiente.id, ""), sender)
    assert sender.calls[0][3][1]


def test_second_resolution_is_ya_resuelto_and_sends_nothing(orders, pendiente):
    sender = FakeSender()
    run(orders, Command("aprobar", pendiente.id, ""), sender)
    sender.calls.clear()
    out = run(orders, Command("rechazar", pendiente.id, "x"), sender)
    assert "ya resuelto" in out.lower() and "aprobado" in out
    assert sender.calls == []
    assert orders.get(pendiente.id).estado == "aprobado"


def test_missing_order(orders):
    sender = FakeSender()
    assert "No existe el pedido 99" in run(orders, Command("aprobar", 99, ""), sender)
    assert sender.calls == []


def test_borrador_is_not_resolvable(orders):
    b = orders.crear_borrador(WA, [PedidoItem(modelo="R", color="N", talle="M", cantidad=1, precio=1)], 1)
    out = run(orders, Command("aprobar", b.id, ""), FakeSender())
    assert orders.get(b.id).estado == "borrador"
    assert "borrador" in out


def test_client_notice_failure_is_reported_but_state_kept(orders, pendiente):
    out = run(orders, Command("aprobar", pendiente.id, ""), FakeSender(fail=True))
    assert orders.get(pendiente.id).estado == "aprobado"
    assert "no se pudo avisar" in out.lower()


def test_help_text_mentions_commands():
    assert "aprobar" in HELP_TEXT and "rechazar" in HELP_TEXT

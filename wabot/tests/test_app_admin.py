import logging

from fastapi.testclient import TestClient

from business.respuesta import Respuesta
from wabot import app as app_module
from wabot.app import anon
from wabot.config import Settings
from wabot.orders import OrderStore, PedidoItem
from wabot.store import MessageStore
from wabot.tests.test_app import NOW, FakeClock, payload, post, text
from wabot.tests.test_notifier import FakeSender

OWNER = "5491125255035"
CLIENT = "5491111111111"


def button(message_id, sender, button_id, timestamp=None):
    message = {
        "from": sender,
        "id": message_id,
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "x"}},
    }
    if timestamp is not None:
        message["timestamp"] = str(int(timestamp))
    return message


def build(tmp_path, responder=None, owner_sender=None):
    db = str(tmp_path / "a.db")
    settings = Settings("v", "s", "tok", "PNID", "v0.0", db, OWNER, frozenset({OWNER}))
    sent = []
    responded = []

    async def sender(to, body):
        sent.append((to, body))

    def default_responder(q, h, c):
        responded.append((q, c))
        return Respuesta("buenas")

    owner_sender = owner_sender or FakeSender()
    app = app_module.create_app(
        settings,
        sender=sender,
        store=MessageStore(db),
        responder=responder or default_responder,
        owner_sender=owner_sender,
        orders=OrderStore(db),
        clock=FakeClock(),
    )
    return TestClient(app), OrderStore(db), sent, responded, owner_sender


def pendiente(orders, wa=CLIENT):
    p = orders.crear_borrador(wa, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    orders.confirmar(p.id)
    return p


def test_admin_text_never_reaches_the_responder(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    post(client, payload(text("a1", sender=OWNER, timestamp=NOW, body="hola")))
    assert responded == []
    assert sent and sent[0][0] == OWNER and "aprobar" in sent[0][1]


def test_admin_text_command_approves_and_notifies_client(tmp_path):
    client, orders, sent, responded, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(text("a2", sender=OWNER, timestamp=NOW, body=f"aprobar {p.id}")))
    assert orders.get(p.id).estado == "aprobado"
    assert responded == []
    assert any(c[0] in ("text", "template") and c[1] == CLIENT for c in owner_sender.calls)


def test_reject_tap_asks_for_a_reason_without_rejecting(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("b1", OWNER, f"rechazar:{p.id}", NOW)))
    assert orders.get(p.id).estado == "pendiente"
    asked = [c for c in owner_sender.calls if c[0] == "buttons" and c[1] == OWNER]
    assert asked and "motivo" in asked[-1][2].lower()
    assert not any(c[1] == CLIENT for c in owner_sender.calls)


def test_next_text_after_reject_tap_is_the_reason(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("b1", OWNER, f"rechazar:{p.id}", NOW)))
    post(client, payload(text("t1", sender=OWNER, timestamp=NOW, body="Se agotó el negro")))
    assert orders.get(p.id).estado == "rechazado"
    assert any("Se agotó el negro" in str(c) for c in owner_sender.calls if c[1] == CLIENT)


def test_sin_motivo_tap_rejects_with_default_reason(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("b1", OWNER, f"rechazar:{p.id}", NOW)))
    post(client, payload(button("b2", OWNER, f"sinmotivo:{p.id}", NOW)))
    assert orders.get(p.id).estado == "rechazado"
    assert any("stock disponible" in str(c) for c in owner_sender.calls if c[1] == CLIENT)


def test_typed_reject_with_reason_still_rejects_immediately(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(text("t1", sender=OWNER, timestamp=NOW, body=f"rechazar {p.id} sin talle")))
    assert orders.get(p.id).estado == "rechazado"
    assert any("sin talle" in str(c) for c in owner_sender.calls if c[1] == CLIENT)


def test_free_text_without_tap_asks_confirmation_for_single_pending(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(text("t1", sender=OWNER, timestamp=NOW, body="no hay stock")))
    assert orders.get(p.id).estado == "pendiente"
    asked = [c for c in owner_sender.calls if c[0] == "buttons" and c[1] == OWNER]
    assert asked and f"rechazo_si:{p.id}" in str(asked[-1])
    post(client, payload(button("b1", OWNER, f"rechazo_si:{p.id}", NOW)))
    assert orders.get(p.id).estado == "rechazado"
    assert any("no hay stock" in str(c) for c in owner_sender.calls if c[1] == CLIENT)


def test_free_text_confirmation_declined_keeps_order_pending(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(text("t1", sender=OWNER, timestamp=NOW, body="no hay stock")))
    post(client, payload(button("b1", OWNER, f"rechazo_no:{p.id}", NOW)))
    assert orders.get(p.id).estado == "pendiente"
    assert "no rechacé" in sent[-1][1]


def test_free_text_with_several_pending_shows_help(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    a = pendiente(orders)
    b = pendiente(orders, wa="5491122222222")
    post(client, payload(text("t1", sender=OWNER, timestamp=NOW, body="no hay stock")))
    assert orders.get(a.id).estado == "pendiente" and orders.get(b.id).estado == "pendiente"
    assert "aprobar" in sent[-1][1]


def test_second_tap_says_ya_resuelto_and_resends_nothing(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("b1", OWNER, f"aprobar:{p.id}", NOW)))
    before = len(owner_sender.calls)
    post(client, payload(button("b2", OWNER, f"rechazar:{p.id}", NOW)))
    assert len(owner_sender.calls) == before
    assert orders.get(p.id).estado == "aprobado"
    assert "ya resuelto" in sent[-1][1].lower()


def test_duplicate_button_message_id_is_processed_once(tmp_path):
    client, orders, sent, _, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("b1", OWNER, f"aprobar:{p.id}", NOW)))
    post(client, payload(button("b1", OWNER, f"aprobar:{p.id}", NOW)))
    assert len(sent) == 1


def test_forged_button_from_client_changes_nothing(tmp_path):
    client, orders, sent, responded, owner_sender = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(button("f1", CLIENT, f"aprobar:{p.id}", NOW)))
    assert orders.get(p.id).estado == "pendiente"
    assert sent == []


def test_client_typing_aprobar_is_an_ordinary_message(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    p = pendiente(orders)
    post(client, payload(text("c1", sender=CLIENT, timestamp=NOW, body=f"aprobar {p.id}")))
    assert orders.get(p.id).estado == "pendiente"
    assert responded == [(f"aprobar {p.id}", CLIENT)]


def test_confirmation_notifies_owner_with_buttons_in_window(tmp_path):
    db_orders = {}

    def responder(q, h, c):
        orders = db_orders["o"]
        p = orders.crear_borrador(c, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
        orders.confirmar(p.id)
        return Respuesta("listo")

    client, orders, sent, _, owner_sender = build(tmp_path, responder=responder)
    db_orders["o"] = orders
    post(client, payload(text("o0", sender=OWNER, timestamp=NOW, body="hola")))
    owner_sender.calls.clear()
    post(client, payload(text("c1", sender=CLIENT, timestamp=NOW, body="sí")))
    kinds = [c for c in owner_sender.calls if c[1] == OWNER]
    assert len(kinds) == 1 and kinds[0][0] == "buttons"
    assert orders.pendientes_sin_avisar() == []


def test_confirmation_outside_window_uses_template(tmp_path):
    def responder(q, h, c):
        p = orders_ref["o"].crear_borrador(c, [PedidoItem(modelo="R", color="N", talle="M", cantidad=1, precio=1)], 1)
        orders_ref["o"].confirmar(p.id)
        return Respuesta("listo")

    orders_ref = {}
    client, orders, sent, _, owner_sender = build(tmp_path, responder=responder)
    orders_ref["o"] = orders
    post(client, payload(text("c1", sender=CLIENT, timestamp=NOW, body="sí")))
    call = [c for c in owner_sender.calls if c[1] == OWNER][0]
    assert call[0] == "template" and call[2] == "borrador_pendiente"


def test_failed_owner_notice_keeps_order_pendiente_and_retries(tmp_path):
    orders_ref = {}

    def responder(q, h, c):
        if "p" not in orders_ref:
            orders_ref["p"] = pendiente(orders_ref["o"], c)
        return Respuesta("listo")

    owner_sender = FakeSender(fail=True)
    client, orders, sent, _, owner_sender = build(tmp_path, responder=responder, owner_sender=owner_sender)
    orders_ref["o"] = orders
    post(client, payload(text("c1", sender=CLIENT, timestamp=NOW, body="sí")))
    p = orders_ref["p"]
    assert orders.get(p.id).estado == "pendiente"
    assert len(orders.pendientes_sin_avisar()) == 1
    owner_sender.fail = False
    post(client, payload(text("c2", sender=CLIENT, timestamp=NOW, body="hola")))
    assert orders.pendientes_sin_avisar() == []
    assert any(c[1] == OWNER for c in owner_sender.calls)


def test_admin_logs_are_anonymized(tmp_path, caplog):
    client, *_ = build(tmp_path)
    with caplog.at_level(logging.INFO, logger="wabot"):
        post(client, payload(text("a9", sender=OWNER, timestamp=NOW, body="hola")))
        post(client, payload(button("b9", OWNER, "aprobar:1", NOW)))
    assert OWNER not in caplog.text
    assert anon(OWNER) in caplog.text


def test_inbound_updates_last_inbound(tmp_path):
    client, orders, *_ = build(tmp_path)
    post(client, payload(text("c1", sender=CLIENT, timestamp=NOW, body="hola")))
    assert MessageStore(str(tmp_path / "a.db")).last_inbound(CLIENT) == NOW


def test_client_adjust_button_shows_rejected_order_and_asks_what_to_change(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    p = pendiente(orders)
    orders.rechazar(p.id)
    post(client, payload(button("wamid.adj", CLIENT, f"ajustar:{p.id}", NOW)))
    assert responded == []
    assert len(sent) == 1 and sent[0][0] == CLIENT
    body = sent[0][1]
    assert "Remera Negro talle M: 6 x $1000" in body
    assert "cambiar" in body.lower()
    history = MessageStore(str(tmp_path / "a.db")).recent(CLIENT, 4)
    assert history[-1] == ("assistant", body)


def test_client_adjust_button_for_unknown_order_runs_as_text_message(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    post(client, payload(button("wamid.adj2", CLIENT, "ajustar:12", NOW)))
    assert len(responded) == 1
    assert "ajustar" in responded[0][0].lower() and "12" in responded[0][0]


def test_client_handoff_button_runs_as_text_message(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    post(client, payload(button("wamid.der", CLIENT, "derivar:12", NOW)))
    assert len(responded) == 1
    assert "persona" in responded[0][0].lower()


def test_client_unknown_button_is_ignored(tmp_path):
    client, orders, sent, responded, _ = build(tmp_path)
    post(client, payload(button("wamid.x", CLIENT, "aprobar:12", NOW)))
    assert responded == [] and sent == []

import asyncio

from wabot.notifier import Notifier
from wabot.orders import EXPIRY_SECONDS, REMINDER_SECONDS, OrderStore, PedidoItem
from wabot.sweeper import run_sweeper, sweep

OWNER = "5491166260601"
CLIENT = "5491168449642"
T0 = 1_000_000.0


class FakeSender:
    def __init__(self):
        self.calls: list[tuple] = []

    async def text(self, to, body):
        self.calls.append(("text", to, body))

    async def buttons(self, to, body, buttons):
        self.calls.append(("buttons", to, body, buttons))

    async def template(self, to, name, params, button_payloads):
        self.calls.append(("template", to, name, params))


class Clock:
    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        return self.now


def setup(tmp_path):
    orders = OrderStore(str(tmp_path / "w.db"))
    sender = FakeSender()
    clock = Clock(T0)
    seen = {OWNER: T0, CLIENT: T0}
    notifier = Notifier(sender, OWNER, lambda wa: seen.get(wa), clock)
    return orders, sender, clock, notifier


def pendiente(orders, avisado=True):
    item = PedidoItem(modelo="Pollera", color="Negro", talle="T3", cantidad=1, precio=9000)
    pedido = orders.crear_borrador(CLIENT, [item], 9000, ahora=T0)
    orders.confirmar(pedido.id, ahora=T0)
    if avisado:
        orders.marcar_avisado(pedido.id, ahora=T0)
    return pedido.id


def run(coro):
    return asyncio.run(coro)


def test_nothing_due_sends_nothing(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pendiente(orders)
    clock.now = T0 + REMINDER_SECONDS - 1
    run(sweep(orders, notifier, clock))
    assert sender.calls == []


def test_reminder_sent_once(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pid = pendiente(orders)
    clock.now = T0 + REMINDER_SECONDS + 1
    run(sweep(orders, notifier, clock))
    run(sweep(orders, notifier, clock))
    assert len(sender.calls) == 1
    kind, to, body, _ = sender.calls[0]
    assert to == OWNER
    assert "Recordatorio" in body
    assert f"aprobar:{pid}" in str(sender.calls[0])
    assert orders.get(pid).estado == "pendiente"


def test_reminder_outside_window_uses_template(tmp_path):
    orders, sender, clock, _ = setup(tmp_path)
    notifier = Notifier(sender, OWNER, lambda wa: None, clock)
    pendiente(orders)
    clock.now = T0 + REMINDER_SECONDS + 1
    run(sweep(orders, notifier, clock))
    assert sender.calls[0][:3] == ("template", OWNER, "borrador_pendiente")


def test_reminder_skipped_when_owner_never_notified(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pendiente(orders, avisado=False)
    clock.now = T0 + REMINDER_SECONDS + 1
    run(sweep(orders, notifier, clock))
    assert sender.calls == []


def test_expiry_marks_and_notifies_client_once(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pid = pendiente(orders)
    clock.now = T0 + EXPIRY_SECONDS + 1
    run(sweep(orders, notifier, clock))
    run(sweep(orders, notifier, clock))
    assert orders.get(pid).estado == "vencido"
    assert len(sender.calls) == 1
    assert sender.calls[0][1] == CLIENT


def test_expiry_wins_over_reminder_after_downtime(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pendiente(orders)
    clock.now = T0 + EXPIRY_SECONDS + 10
    run(sweep(orders, notifier, clock))
    assert [c[1] for c in sender.calls] == [CLIENT]


def test_resolved_orders_are_ignored(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pid = pendiente(orders)
    orders.aprobar(pid)
    clock.now = T0 + EXPIRY_SECONDS + 10
    run(sweep(orders, notifier, clock))
    assert sender.calls == []
    assert orders.get(pid).estado == "aprobado"


def test_failed_reminder_is_retried(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pendiente(orders)
    clock.now = T0 + REMINDER_SECONDS + 1

    async def boom(*args, **kwargs):
        raise RuntimeError("down")

    original = sender.buttons
    sender.buttons = boom
    run(sweep(orders, notifier, clock))
    assert sender.calls == []
    sender.buttons = original
    run(sweep(orders, notifier, clock))
    assert len(sender.calls) == 1


def test_run_sweeper_survives_errors_and_loops(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    pendiente(orders)
    clock.now = T0 + REMINDER_SECONDS + 1
    ticks = []

    async def sleep(seconds):
        ticks.append(seconds)
        if len(ticks) >= 3:
            raise asyncio.CancelledError

    async def go():
        try:
            await run_sweeper(orders, notifier, clock, 60.0, sleep)
        except asyncio.CancelledError:
            pass

    run(go())
    assert ticks == [60.0, 60.0, 60.0]
    assert len(sender.calls) == 1


def test_reason_wait_timeout_rejects_with_default_reason(tmp_path):
    orders, sender, clock, notifier = setup(tmp_path)
    p = orders.crear_borrador(CLIENT, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    orders.confirmar(p.id)
    orders.esperar_motivo(p.id, T0)
    clock.now = T0 + 10_000
    asyncio.run(sweep(orders, notifier, clock))
    assert orders.get(p.id).estado == "rechazado"
    assert any("stock disponible" in str(c) for c in sender.calls if c[1] == CLIENT)


def test_run_pruner_poda_en_cada_ciclo():
    from wabot.sweeper import run_pruner

    class Store:
        def __init__(self):
            self.calls = 0

        def prune(self, retention_days, max_turns_per_sender):
            self.calls += 1

    store = Store()
    ciclos = []

    async def sleep(_):
        ciclos.append(1)
        if len(ciclos) == 3:
            raise asyncio.CancelledError

    try:
        asyncio.run(run_pruner(store, 365, 200, 3600.0, sleep))
    except asyncio.CancelledError:
        pass
    assert store.calls == 3


def test_run_pruner_sobrevive_a_un_error():
    from wabot.sweeper import run_pruner

    class Store:
        def __init__(self):
            self.calls = 0

        def prune(self, retention_days, max_turns_per_sender):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("boom")

    store = Store()
    n = []

    async def sleep(_):
        n.append(1)
        if len(n) == 2:
            raise asyncio.CancelledError

    try:
        asyncio.run(run_pruner(store, 365, 200, 3600.0, sleep))
    except asyncio.CancelledError:
        pass
    assert store.calls == 2

import asyncio

import pytest

from business.catalogo.fuente import FuenteNoDisponible, Variante
from business.catalogo.memoria import CatalogoMemoria
from wabot.admin import Command, handle_command
from wabot.notifier import Notifier
from wabot.orders import OrderStore, PedidoItem
from wabot.stock import StockSync
from wabot.tests.test_notifier import FakeSender

WA = "5491100000000"


def variante(unidades: int = 10) -> Variante:
    return Variante(modelo="Remera", color="Negro", talle="M", unidades=unidades, precio=1000, categoria="Remeras", descripcion="x")


@pytest.fixture
def orders(tmp_path):
    return OrderStore(str(tmp_path / "o.db"))


@pytest.fixture
def pendiente(orders):
    p = orders.crear_borrador(WA, [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)], 6000)
    orders.confirmar(p.id)
    return p


def run(orders, command, stock):
    notifier = Notifier(FakeSender(), "5491125255035", lambda wa: None, lambda: 0.0)
    return asyncio.run(handle_command(command, orders, notifier, stock))


def unidades(fuente) -> int:
    return fuente.buscar_variantes("Remera")[0].unidades


def test_approve_decrements_stock_once(orders, pendiente):
    fuente = CatalogoMemoria([variante(10)])
    stock = StockSync(fuente, orders, True)
    out = run(orders, Command("aprobar", pendiente.id, ""), stock)
    assert unidades(fuente) == 4
    assert "Stock actualizado" in out
    assert stock.aplicar(orders.get(pendiente.id)) == ""
    assert unidades(fuente) == 4


def test_switch_off_leaves_stock_untouched(orders, pendiente):
    fuente = CatalogoMemoria([variante(10)])
    out = run(orders, Command("aprobar", pendiente.id, ""), StockSync(fuente, orders, False))
    assert unidades(fuente) == 10
    assert "tock" not in out


def test_no_source_disables_sync(orders):
    assert not StockSync(None, orders, True).enabled


def test_reject_does_not_touch_stock(orders, pendiente):
    fuente = CatalogoMemoria([variante(10)])
    run(orders, Command("rechazar", pendiente.id, ""), StockSync(fuente, orders, True))
    assert unidades(fuente) == 10


def test_insufficient_stock_tells_owner(orders, pendiente):
    fuente = CatalogoMemoria([variante(2)])
    out = run(orders, Command("aprobar", pendiente.id, ""), StockSync(fuente, orders, True))
    assert orders.get(pendiente.id).estado == "aprobado"
    assert "Remera Negro M x6" in out and "a mano" in out


def test_source_failure_keeps_order_approved_and_allows_retry(orders, pendiente):
    class Caida(CatalogoMemoria):
        def descontar_stock(self, items):
            raise FuenteNoDisponible("x")

    out = run(orders, Command("aprobar", pendiente.id, ""), StockSync(Caida([variante()]), orders, True))
    assert orders.get(pendiente.id).estado == "aprobado"
    assert "No pude actualizar el stock" in out
    fuente = CatalogoMemoria([variante(10)])
    assert StockSync(fuente, orders, True).aplicar(orders.get(pendiente.id)) == "Stock actualizado."
    assert unidades(fuente) == 4


def test_claim_requires_approved(orders, pendiente):
    assert not orders.reclamar_descuento_stock(pendiente.id)
    orders.aprobar(pendiente.id)
    assert orders.reclamar_descuento_stock(pendiente.id)
    assert not orders.reclamar_descuento_stock(pendiente.id)


def test_stock_switch_env(monkeypatch):
    from wabot.stock import stock_enabled

    monkeypatch.delenv("STOCK_DECREMENT", raising=False)
    assert stock_enabled()
    monkeypatch.setenv("STOCK_DECREMENT", "1")
    assert stock_enabled()
    for off in ("0", "false", "no", "off"):
        monkeypatch.setenv("STOCK_DECREMENT", off)
        assert not stock_enabled()

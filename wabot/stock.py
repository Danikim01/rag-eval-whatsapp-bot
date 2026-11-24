import os

from business.catalogo.fuente import FuenteCatalogo, FuenteNoDisponible, ItemStock
from wabot.orders import OrderStore, Pedido

ENV_SWITCH = "STOCK_DECREMENT"


def build_stock(orders: OrderStore) -> "StockSync":
    from business.catalogo.sheet import ENV_URL, SheetCatalogo

    fuente = SheetCatalogo.from_env() if os.environ.get(ENV_URL) else None
    return StockSync(fuente, orders, stock_enabled())


def stock_enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "1").strip().lower() not in {"0", "false", "no", "off"}


class StockSync:
    def __init__(self, fuente: FuenteCatalogo | None, orders: OrderStore, enabled: bool) -> None:
        self._fuente = fuente
        self._orders = orders
        self._enabled = enabled and fuente is not None

    @property
    def enabled(self) -> bool:
        return self._enabled

    def aplicar(self, pedido: Pedido) -> str:
        if not self._enabled or self._fuente is None:
            return ""
        if not self._orders.reclamar_descuento_stock(pedido.id):
            return ""
        items = [ItemStock(modelo=i.modelo, color=i.color, talle=i.talle, cantidad=i.cantidad) for i in pedido.items]
        try:
            resultado = self._fuente.descontar_stock(items)
        except FuenteNoDisponible:
            self._orders.liberar_descuento_stock(pedido.id)
            return "No pude actualizar el stock, ajustalo a mano."
        if resultado.completo:
            return "Stock actualizado."
        detalle = ", ".join(f"{i.modelo} {i.color} {i.talle} x{i.cantidad}" for i in resultado.faltantes)
        return f"Stock actualizado salvo: {detalle}. Ajustalo a mano."

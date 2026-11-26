import pytest

from wabot.orders import OrderStore, PedidoItem


@pytest.fixture
def store(tmp_path):
    return OrderStore(str(tmp_path / "orders.db"))


def items():
    return [PedidoItem(modelo="Remera", color="Negro", talle="M", cantidad=6, precio=1000)]


def test_crear_borrador_guarda_items_y_total(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    assert pedido.estado == "borrador"
    assert pedido.total == 6000
    assert pedido.items == items()
    assert pedido.reemplaza_a is None
    assert store.get(pedido.id) == pedido


def test_borrador_abierto_es_del_cliente(store):
    store.crear_borrador("111", items(), 6000, ahora=100)
    assert store.borrador_abierto("222") is None
    assert store.borrador_abierto("111").estado == "borrador"


def test_nuevo_borrador_cancela_el_anterior_y_lo_referencia(store):
    viejo = store.crear_borrador("111", items(), 6000, ahora=100)
    nuevo = store.crear_borrador("111", items(), 7000, ahora=200)
    assert nuevo.reemplaza_a == viejo.id
    assert store.get(viejo.id).estado == "cancelado"
    assert store.borrador_abierto("111").id == nuevo.id


def test_nuevo_borrador_no_toca_pedidos_pendientes(store):
    primero = store.crear_borrador("111", items(), 6000, ahora=100)
    store.confirmar(primero.id, ahora=150)
    segundo = store.crear_borrador("111", items(), 7000, ahora=200)
    assert segundo.reemplaza_a is None
    assert store.get(primero.id).estado == "pendiente"


def test_confirmar_pasa_a_pendiente_con_plazos(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    assert store.confirmar(pedido.id, ahora=1000) is True
    confirmado = store.get(pedido.id)
    assert confirmado.estado == "pendiente"
    assert confirmado.recordado_en == 1000 + 2 * 3600
    assert confirmado.vence_en == 1000 + 24 * 3600


def test_confirmar_es_idempotente(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    assert store.confirmar(pedido.id, ahora=1000) is True
    assert store.confirmar(pedido.id, ahora=2000) is False
    assert store.get(pedido.id).vence_en == 1000 + 24 * 3600


def test_cancelar_solo_borradores(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    assert store.cancelar(pedido.id) is True
    assert store.get(pedido.id).estado == "cancelado"
    assert store.cancelar(pedido.id) is False


def test_cancelar_no_toca_pendientes(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    store.confirmar(pedido.id, ahora=100)
    assert store.cancelar(pedido.id) is False
    assert store.get(pedido.id).estado == "pendiente"


@pytest.mark.parametrize("accion,estado", [("aprobar", "aprobado"), ("rechazar", "rechazado"), ("vencer", "vencido")])
def test_resolver_pendiente_una_sola_vez(store, accion, estado):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    store.confirmar(pedido.id, ahora=100)
    assert getattr(store, accion)(pedido.id) is True
    assert store.get(pedido.id).estado == estado
    assert getattr(store, accion)(pedido.id) is False
    for otra in ("aprobar", "rechazar", "vencer"):
        assert getattr(store, otra)(pedido.id) is False
    assert store.get(pedido.id).estado == estado


@pytest.mark.parametrize("accion", ["aprobar", "rechazar", "vencer"])
def test_un_borrador_no_se_resuelve(store, accion):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    assert getattr(store, accion)(pedido.id) is False
    assert store.get(pedido.id).estado == "borrador"


def test_get_inexistente(store):
    assert store.get(999) is None
    assert store.aprobar(999) is False


def test_persiste_entre_instancias(tmp_path):
    path = str(tmp_path / "orders.db")
    pedido = OrderStore(path).crear_borrador("111", items(), 6000, ahora=100)
    assert OrderStore(path).get(pedido.id) == pedido


def test_pendientes_sin_avisar_y_marcar(store):
    a = store.crear_borrador("111", items(), 6000, ahora=100)
    b = store.crear_borrador("222", items(), 7000, ahora=100)
    assert store.pendientes_sin_avisar("111") == []
    store.confirmar(a.id, ahora=100)
    store.confirmar(b.id, ahora=100)
    assert [p.id for p in store.pendientes_sin_avisar("111")] == [a.id]
    assert {p.id for p in store.pendientes_sin_avisar()} == {a.id, b.id}
    assert store.marcar_avisado(a.id, ahora=200) is True
    assert store.marcar_avisado(a.id, ahora=300) is False
    assert [p.id for p in store.pendientes_sin_avisar()] == [b.id]


def test_resuelto_no_se_vuelve_a_avisar(store):
    pedido = store.crear_borrador("111", items(), 6000, ahora=100)
    store.confirmar(pedido.id, ahora=100)
    store.aprobar(pedido.id)
    assert store.pendientes_sin_avisar() == []


def test_migra_base_existente_sin_columna(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE pedidos (id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, items TEXT NOT NULL, "
        "total INTEGER NOT NULL, estado TEXT NOT NULL, reemplaza_a INTEGER, creado_en REAL NOT NULL, "
        "recordado_en REAL, vence_en REAL)"
    )
    conn.commit()
    conn.close()
    pedido = OrderStore(path).crear_borrador("111", items(), 6000, ahora=100)
    assert OrderStore(path).get(pedido.id) == pedido


DAY = 86400


def _pedido_en_estado(store, wa_id, estado, creado_en):
    pedido = store.crear_borrador(wa_id, items(), 6000, ahora=creado_en)
    if estado == "cancelado":
        store.cancelar(pedido.id)
        return pedido
    if estado == "borrador":
        return pedido
    store.confirmar(pedido.id, ahora=creado_en)
    if estado == "aprobado":
        store.aprobar(pedido.id)
    elif estado == "rechazado":
        store.rechazar(pedido.id)
    elif estado == "vencido":
        store.vencer(pedido.id)
    return pedido


@pytest.mark.parametrize("estado", ["aprobado", "rechazado", "vencido", "cancelado"])
def test_prune_borra_pedidos_terminales_viejos(store, estado):
    viejo = _pedido_en_estado(store, "111", estado, creado_en=0)
    store.prune(retention_days=30, ahora=40 * DAY)
    assert store.get(viejo.id) is None


@pytest.mark.parametrize("estado", ["borrador", "pendiente"])
def test_prune_conserva_pedidos_abiertos_aunque_sean_viejos(store, estado):
    abierto = _pedido_en_estado(store, "111", estado, creado_en=0)
    store.prune(retention_days=30, ahora=400 * DAY)
    assert store.get(abierto.id) is not None


def test_prune_conserva_pedidos_terminales_recientes(store):
    reciente = _pedido_en_estado(store, "111", "aprobado", creado_en=35 * DAY)
    store.prune(retention_days=30, ahora=40 * DAY)
    assert store.get(reciente.id) is not None


def test_ultimo_pedido_vivo_ignora_cancelados_y_borradores(store):
    assert store.ultimo_pedido_vivo("w") is None
    a = store.crear_borrador("w", items(), 10)
    store.confirmar(a.id)
    b = store.crear_borrador("w", items(), 10)
    assert store.ultimo_pedido_vivo("w").id == a.id
    store.cancelar(b.id)
    assert store.ultimo_pedido_vivo("w").estado == "pendiente"

from business.estado import TTL_SEGUNDOS, EstadoConversacion
from wabot.store import MessageStore


class Reloj:
    def __init__(self, ahora: float = 1000.0) -> None:
        self.ahora = ahora

    def __call__(self) -> float:
        return self.ahora


def abrir(tmp_path, reloj):
    return MessageStore(str(tmp_path / "s.db"), clock=reloj)


def test_estado_save_y_get(tmp_path):
    store = abrir(tmp_path, Reloj())
    store.save("5491", EstadoConversacion(modelo="Runner", colores=["negro"], cantidad=2))
    recuperado = store.get("5491")
    assert recuperado is not None
    assert recuperado.modelo == "Runner"
    assert recuperado.colores == ["negro"]
    assert recuperado.cantidad == 2


def test_estado_inexistente_es_none(tmp_path):
    assert abrir(tmp_path, Reloj()).get("5491") is None


def test_estado_aislado_por_cliente(tmp_path):
    store = abrir(tmp_path, Reloj())
    store.save("a", EstadoConversacion(modelo="Runner"))
    store.save("b", EstadoConversacion(modelo="Urban"))
    assert store.get("a").modelo == "Runner"
    assert store.get("b").modelo == "Urban"
    assert store.get("c") is None


def test_estado_vigente_dentro_de_ttl(tmp_path):
    reloj = Reloj()
    store = abrir(tmp_path, reloj)
    store.save("a", EstadoConversacion(modelo="Runner"))
    reloj.ahora += TTL_SEGUNDOS - 1
    assert store.get("a") is not None


def test_estado_vence_pasado_el_ttl(tmp_path):
    reloj = Reloj()
    store = abrir(tmp_path, reloj)
    store.save("a", EstadoConversacion(modelo="Runner"))
    reloj.ahora += TTL_SEGUNDOS + 1
    assert store.get("a") is None


def test_estado_save_renueva_ttl(tmp_path):
    reloj = Reloj()
    store = abrir(tmp_path, reloj)
    store.save("a", EstadoConversacion(modelo="Runner"))
    reloj.ahora += TTL_SEGUNDOS - 10
    store.save("a", EstadoConversacion(modelo="Runner", cantidad=2))
    reloj.ahora += TTL_SEGUNDOS - 10
    assert store.get("a").cantidad == 2


def test_estado_save_reemplaza(tmp_path):
    store = abrir(tmp_path, Reloj())
    store.save("a", EstadoConversacion(modelo="Runner", cantidad=2))
    store.save("a", EstadoConversacion(modelo="Urban"))
    estado = store.get("a")
    assert estado.modelo == "Urban"
    assert estado.cantidad is None


def test_estado_clear(tmp_path):
    store = abrir(tmp_path, Reloj())
    store.save("a", EstadoConversacion(modelo="Runner"))
    store.save("b", EstadoConversacion(modelo="Urban"))
    store.clear("a")
    assert store.get("a") is None
    assert store.get("b") is not None


def test_estado_persiste_al_reabrir(tmp_path):
    reloj = Reloj()
    abrir(tmp_path, reloj).save("a", EstadoConversacion(modelo="Runner"))
    assert abrir(tmp_path, reloj).get("a").modelo == "Runner"


def test_prune_borra_estados_vencidos(tmp_path):
    reloj = Reloj()
    store = abrir(tmp_path, reloj)
    store.save("viejo", EstadoConversacion(modelo="Runner"))
    reloj.ahora += TTL_SEGUNDOS + 1
    store.save("nuevo", EstadoConversacion(modelo="Urban"))
    store.prune(retention_days=30, max_turns_per_sender=50)
    filas = store._conn.execute("SELECT wa_id FROM conversation_state").fetchall()
    assert filas == [("nuevo",)]


def test_prune_borra_last_inbound_vencido(tmp_path):
    reloj = Reloj(ahora=100 * 86400.0)
    store = abrir(tmp_path, reloj)
    store.touch_inbound("viejo", 1.0)
    store.touch_inbound("nuevo", reloj.ahora)
    store.prune(retention_days=30, max_turns_per_sender=50)
    assert store.last_inbound("viejo") is None
    assert store.last_inbound("nuevo") == reloj.ahora


def test_prune_compacta_el_archivo(tmp_path):
    import os

    reloj = Reloj()
    store = abrir(tmp_path, reloj)
    for i in range(400):
        store.save(f"w{i}", EstadoConversacion(modelo="Runner" * 20))
    store._conn.commit()
    antes = os.path.getsize(tmp_path / "s.db")
    reloj.ahora += TTL_SEGUNDOS + 1
    store.prune(retention_days=30, max_turns_per_sender=50)
    assert os.path.getsize(tmp_path / "s.db") < antes

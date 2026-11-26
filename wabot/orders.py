import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass

from pydantic import BaseModel

from wabot.timing import env_seconds

REMINDER_SECONDS = env_seconds("ORDER_REMINDER_SECONDS", 2 * 3600)
EXPIRY_SECONDS = env_seconds("ORDER_EXPIRY_SECONDS", 24 * 3600)
REASON_WAIT_SECONDS = env_seconds("ORDER_REASON_SECONDS", 300)


class PedidoItem(BaseModel):
    modelo: str
    color: str
    talle: str
    cantidad: int
    precio: int


@dataclass(frozen=True)
class Pedido:
    id: int
    wa_id: str
    items: list[PedidoItem]
    total: int
    estado: str
    reemplaza_a: int | None
    creado_en: float
    recordado_en: float | None
    vence_en: float | None


TRANSITIONS = {
    "confirmar": ("borrador", "pendiente"),
    "cancelar": ("borrador", "cancelado"),
    "aprobar": ("pendiente", "aprobado"),
    "rechazar": ("pendiente", "rechazado"),
    "vencer": ("pendiente", "vencido"),
}

TERMINAL_STATES = ("aprobado", "rechazado", "vencido", "cancelado")

COLUMNS = "id, wa_id, items, total, estado, reemplaza_a, creado_en, recordado_en, vence_en"


def _pedido(row: tuple) -> Pedido:
    return Pedido(
        id=row[0],
        wa_id=row[1],
        items=[PedidoItem(**i) for i in json.loads(row[2])],
        total=row[3],
        estado=row[4],
        reemplaza_a=row[5],
        creado_en=row[6],
        recordado_en=row[7],
        vence_en=row[8],
    )


class OrderStore:
    def __init__(self, path: str):
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS pedidos ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "wa_id TEXT NOT NULL, "
                "items TEXT NOT NULL, "
                "total INTEGER NOT NULL, "
                "estado TEXT NOT NULL, "
                "reemplaza_a INTEGER, "
                "creado_en REAL NOT NULL, "
                "recordado_en REAL, "
                "vence_en REAL)"
            )
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(pedidos)")}
            if "avisado_en" not in columns:
                self._conn.execute("ALTER TABLE pedidos ADD COLUMN avisado_en REAL")
            if "recordatorio_enviado_en" not in columns:
                self._conn.execute("ALTER TABLE pedidos ADD COLUMN recordatorio_enviado_en REAL")
            if "stock_descontado_en" not in columns:
                self._conn.execute("ALTER TABLE pedidos ADD COLUMN stock_descontado_en REAL")
            if "motivo_pedido_en" not in columns:
                self._conn.execute("ALTER TABLE pedidos ADD COLUMN motivo_pedido_en REAL")
            if "motivo_propuesto" not in columns:
                self._conn.execute("ALTER TABLE pedidos ADD COLUMN motivo_propuesto TEXT")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_pedidos_wa ON pedidos (wa_id, estado)")
            self._conn.commit()

    def crear_borrador(self, wa_id: str, items: list[PedidoItem], total: int, ahora: float | None = None) -> Pedido:
        ahora = time.time() if ahora is None else ahora
        payload = json.dumps([i.model_dump() for i in items])
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM pedidos WHERE wa_id = ? AND estado = 'borrador' ORDER BY id DESC LIMIT 1",
                (wa_id,),
            ).fetchone()
            anterior = row[0] if row else None
            if anterior is not None:
                self._conn.execute("UPDATE pedidos SET estado = 'cancelado' WHERE wa_id = ? AND estado = 'borrador'", (wa_id,))
            cursor = self._conn.execute(
                "INSERT INTO pedidos (wa_id, items, total, estado, reemplaza_a, creado_en) VALUES (?, ?, ?, 'borrador', ?, ?)",
                (wa_id, payload, total, anterior, ahora),
            )
            self._conn.commit()
            new_id = cursor.lastrowid
        pedido = self.get(new_id)
        assert pedido is not None
        return pedido

    def get(self, pedido_id: int) -> Pedido | None:
        with self._lock:
            row = self._conn.execute(f"SELECT {COLUMNS} FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        return _pedido(row) if row else None

    def borrador_abierto(self, wa_id: str) -> Pedido | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE wa_id = ? AND estado = 'borrador' ORDER BY id DESC LIMIT 1",
                (wa_id,),
            ).fetchone()
        return _pedido(row) if row else None

    def ultimo_pedido_vivo(self, wa_id: str) -> Pedido | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE wa_id = ? AND estado IN ('pendiente', 'aprobado') ORDER BY id DESC LIMIT 1",
                (wa_id,),
            ).fetchone()
        return _pedido(row) if row else None

    def _transition(self, name: str, pedido_id: int, extra: str = "", params: tuple = ()) -> bool:
        origen, destino = TRANSITIONS[name]
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE pedidos SET estado = ?{extra} WHERE id = ? AND estado = ?",
                (destino, *params, pedido_id, origen),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def confirmar(self, pedido_id: int, ahora: float | None = None) -> bool:
        ahora = time.time() if ahora is None else ahora
        return self._transition(
            "confirmar",
            pedido_id,
            ", recordado_en = ?, vence_en = ?",
            (ahora + REMINDER_SECONDS, ahora + EXPIRY_SECONDS),
        )

    def pendientes_sin_avisar(self, wa_id: str | None = None) -> list[Pedido]:
        query = f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' AND avisado_en IS NULL"
        params: tuple = ()
        if wa_id is not None:
            query += " AND wa_id = ?"
            params = (wa_id,)
        with self._lock:
            rows = self._conn.execute(query + " ORDER BY id", params).fetchall()
        return [_pedido(row) for row in rows]

    def marcar_avisado(self, pedido_id: int, ahora: float | None = None) -> bool:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE pedidos SET avisado_en = ? WHERE id = ? AND estado = 'pendiente' AND avisado_en IS NULL",
                (ahora, pedido_id),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def por_recordar(self, ahora: float | None = None) -> list[Pedido]:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' AND avisado_en IS NOT NULL "
                "AND recordatorio_enviado_en IS NULL AND recordado_en <= ? AND vence_en > ? ORDER BY id",
                (ahora, ahora),
            ).fetchall()
        return [_pedido(row) for row in rows]

    def marcar_recordado(self, pedido_id: int, ahora: float | None = None) -> bool:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE pedidos SET recordatorio_enviado_en = ? "
                "WHERE id = ? AND estado = 'pendiente' AND recordatorio_enviado_en IS NULL",
                (ahora, pedido_id),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def por_vencer(self, ahora: float | None = None) -> list[Pedido]:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' AND vence_en <= ? ORDER BY id",
                (ahora,),
            ).fetchall()
        return [_pedido(row) for row in rows]

    def prune(self, retention_days: int, max_turns_per_sender: int = 0, ahora: float | None = None) -> None:
        ahora = time.time() if ahora is None else ahora
        cutoff = ahora - retention_days * 86400
        marks = ", ".join("?" for _ in TERMINAL_STATES)
        with self._lock:
            self._conn.execute(
                f"DELETE FROM pedidos WHERE estado IN ({marks}) AND creado_en < ?",
                (*TERMINAL_STATES, cutoff),
            )
            self._conn.commit()
            self._conn.execute("VACUUM")

    def cancelar(self, pedido_id: int) -> bool:
        return self._transition("cancelar", pedido_id)

    def aprobar(self, pedido_id: int) -> bool:
        return self._transition("aprobar", pedido_id)

    def rechazar(self, pedido_id: int) -> bool:
        return self._transition("rechazar", pedido_id)

    def vencer(self, pedido_id: int) -> bool:
        return self._transition("vencer", pedido_id)

    def reclamar_descuento_stock(self, pedido_id: int, ahora: float | None = None) -> bool:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE pedidos SET stock_descontado_en = ? "
                "WHERE id = ? AND estado = 'aprobado' AND stock_descontado_en IS NULL",
                (ahora, pedido_id),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def liberar_descuento_stock(self, pedido_id: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE pedidos SET stock_descontado_en = NULL WHERE id = ?", (pedido_id,))
            self._conn.commit()

    def pendientes(self) -> list[Pedido]:
        with self._lock:
            rows = self._conn.execute(f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' ORDER BY id").fetchall()
        return [_pedido(row) for row in rows]

    def esperar_motivo(self, pedido_id: int, ahora: float | None = None) -> bool:
        ahora = time.time() if ahora is None else ahora
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE pedidos SET motivo_pedido_en = ? WHERE id = ? AND estado = 'pendiente'",
                (ahora, pedido_id),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def esperando_motivo(self) -> list[Pedido]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' AND motivo_pedido_en IS NOT NULL "
                "ORDER BY motivo_pedido_en DESC, id DESC"
            ).fetchall()
        return [_pedido(row) for row in rows]

    def motivos_vencidos(self, ahora: float, espera: float) -> list[Pedido]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {COLUMNS} FROM pedidos WHERE estado = 'pendiente' AND motivo_pedido_en IS NOT NULL "
                "AND motivo_pedido_en <= ? ORDER BY id",
                (ahora - espera,),
            ).fetchall()
        return [_pedido(row) for row in rows]

    def proponer_motivo(self, pedido_id: int, texto: str) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE pedidos SET motivo_propuesto = ? WHERE id = ? AND estado = 'pendiente'",
                (texto, pedido_id),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def motivo_propuesto(self, pedido_id: int) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT motivo_propuesto FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        return row[0] if row else None

    def descartar_motivo_propuesto(self, pedido_id: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE pedidos SET motivo_propuesto = NULL WHERE id = ?", (pedido_id,))
            self._conn.commit()

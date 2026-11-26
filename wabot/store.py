import os
import sqlite3
import threading
import time
from collections.abc import Callable

from business.estado import TTL_SEGUNDOS, EstadoConversacion


class MessageStore:
    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS mensajes ("
                "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "message_id TEXT NOT NULL UNIQUE, "
                "wa_id TEXT NOT NULL DEFAULT '', "
                "texto TEXT NOT NULL DEFAULT '', "
                "respuesta TEXT, "
                "estado TEXT NOT NULL DEFAULT 'recibido' "
                "CHECK (estado IN ('recibido', 'procesado', 'fallido')), "
                "intentos INTEGER NOT NULL DEFAULT 0, "
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_mensajes_wa ON mensajes (wa_id, seq)")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS last_inbound (wa_id TEXT PRIMARY KEY, ts REAL NOT NULL)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS conversation_state ("
                "wa_id TEXT PRIMARY KEY, "
                "state TEXT NOT NULL, "
                "updated_at REAL NOT NULL)"
            )
            self._conn.commit()

    def get(self, wa_id: str) -> EstadoConversacion | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT state, updated_at FROM conversation_state WHERE wa_id = ?", (wa_id,)
            ).fetchone()
            if row is None:
                return None
            if self._clock() - row[1] > TTL_SEGUNDOS:
                self._conn.execute("DELETE FROM conversation_state WHERE wa_id = ?", (wa_id,))
                self._conn.commit()
                return None
        return EstadoConversacion.model_validate_json(row[0])

    def save(self, wa_id: str, estado: EstadoConversacion) -> None:
        ahora = self._clock()
        guardado = estado.model_copy(update={"updated_at": ahora})
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversation_state (wa_id, state, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(wa_id) DO UPDATE SET "
                "state = excluded.state, updated_at = excluded.updated_at",
                (wa_id, guardado.model_dump_json(), ahora),
            )
            self._conn.commit()

    def clear(self, wa_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM conversation_state WHERE wa_id = ?", (wa_id,))
            self._conn.commit()

    def ping(self) -> None:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()

    def recent(self, wa_id: str, n: int) -> list[tuple[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT texto, respuesta FROM mensajes "
                "WHERE wa_id = ? AND estado = 'procesado' AND respuesta IS NOT NULL "
                "ORDER BY seq DESC LIMIT ?",
                (wa_id, (n + 1) // 2),
            ).fetchall()
        entries: list[tuple[str, str]] = []
        for texto, respuesta in reversed(rows):
            entries.append(("user", texto))
            entries.append(("assistant", respuesta))
        return entries[-n:] if n > 0 else []

    def claim(self, message_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO mensajes (message_id, estado) VALUES (?, 'procesado')",
                (message_id,),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def release(self, message_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM mensajes WHERE message_id = ?", (message_id,))
            self._conn.commit()

    def enqueue(self, message_id: str, wa_id: str, text: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO mensajes (message_id, wa_id, texto) VALUES (?, ?, ?)",
                (message_id, wa_id, text),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def pending(self, max_age_hours: float = 24) -> list[tuple[str, str, str]]:
        with self._lock:
            self._conn.execute(
                "UPDATE mensajes SET estado = 'fallido' "
                "WHERE estado = 'recibido' AND created_at < datetime('now', ?)",
                (f"-{max_age_hours} hours",),
            )
            self._conn.commit()
            rows = self._conn.execute(
                "SELECT message_id, wa_id, texto FROM mensajes WHERE estado = 'recibido' ORDER BY seq"
            ).fetchall()
        return [(m, w, t) for m, w, t in rows]

    def touch_inbound(self, wa_id: str, ts: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO last_inbound (wa_id, ts) VALUES (?, ?) "
                "ON CONFLICT(wa_id) DO UPDATE SET ts = MAX(ts, excluded.ts)",
                (wa_id, ts),
            )
            self._conn.commit()

    def last_inbound(self, wa_id: str) -> float | None:
        with self._lock:
            row = self._conn.execute("SELECT ts FROM last_inbound WHERE wa_id = ?", (wa_id,)).fetchone()
        return row[0] if row else None

    def is_done(self, message_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM mensajes WHERE message_id = ? AND estado = 'procesado'", (message_id,)
            ).fetchone()
        return row is not None

    def complete(self, message_id: str, wa_id: str, user_text: str, reply: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO mensajes (message_id, wa_id, texto, respuesta, estado) "
                "VALUES (?, ?, ?, ?, 'procesado') "
                "ON CONFLICT(message_id) DO UPDATE SET "
                "wa_id = excluded.wa_id, texto = excluded.texto, "
                "respuesta = excluded.respuesta, estado = 'procesado'",
                (message_id, wa_id, user_text, reply),
            )
            self._conn.commit()

    def record_failure(self, message_id: str, max_attempts: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE mensajes SET intentos = intentos + 1, "
                "estado = CASE WHEN intentos + 1 >= ? THEN 'fallido' ELSE estado END "
                "WHERE message_id = ?",
                (max_attempts, message_id),
            )
            self._conn.commit()

    def prune(self, retention_days: int, max_turns_per_sender: int) -> None:
        cutoff = f"-{retention_days} days"
        with self._lock:
            self._conn.execute("DELETE FROM mensajes WHERE created_at < datetime('now', ?)", (cutoff,))
            self._conn.execute(
                "DELETE FROM conversation_state WHERE updated_at < ?",
                (self._clock() - TTL_SEGUNDOS,),
            )
            self._conn.execute(
                "DELETE FROM mensajes WHERE seq IN ("
                "SELECT seq FROM ("
                "SELECT seq, ROW_NUMBER() OVER (PARTITION BY wa_id ORDER BY seq DESC) AS rn "
                "FROM mensajes WHERE respuesta IS NOT NULL"
                ") WHERE rn > ?)",
                (max_turns_per_sender,),
            )
            self._conn.execute(
                "DELETE FROM last_inbound WHERE ts < ?",
                (self._clock() - retention_days * 86400,),
            )
            self._conn.commit()
            self._conn.execute("VACUUM")

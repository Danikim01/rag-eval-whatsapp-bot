import logging
import sqlite3
import threading
from typing import Protocol

MARCADOR = "[truncado]"
MAX_ARGUMENTOS = 1000
MAX_RESULTADO = 1500

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS corridas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_hmac TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    duracion_ms INTEGER,
    desenlace TEXT
);
CREATE TABLE IF NOT EXISTS llamadas_tool (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    corrida_id INTEGER NOT NULL,
    nombre TEXT NOT NULL,
    argumentos TEXT NOT NULL,
    resultado TEXT NOT NULL,
    duracion_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_corridas_cliente ON corridas(cliente_hmac, created_at);
CREATE INDEX IF NOT EXISTS idx_llamadas_corrida ON llamadas_tool(corrida_id);
"""


class Run(Protocol):
    def tool(self, name: str, arguments: str, result: str, seconds: float) -> None: ...

    def finish(self, outcome: str) -> None: ...


class Tracer(Protocol):
    def start(self, cliente_hmac: str, secretos: tuple[str, ...] = ()) -> Run: ...

    def prune(self, retention_days: int) -> int: ...

    def derivo_reciente(self, cliente_hmac: str, segundos: int) -> bool: ...


class _NoopRun:
    def tool(self, name: str, arguments: str, result: str, seconds: float) -> None:
        return None

    def finish(self, outcome: str) -> None:
        return None


class NoopTracer:
    def start(self, cliente_hmac: str, secretos: tuple[str, ...] = ()) -> Run:
        return _NoopRun()

    def prune(self, retention_days: int) -> int:
        return 0

    def derivo_reciente(self, cliente_hmac: str, segundos: int) -> bool:
        return False


def _truncar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    return texto[: limite - len(MARCADOR)] + MARCADOR


def _redactar(texto: str, secretos: tuple[str, ...]) -> str:
    for secreto in secretos:
        if secreto:
            texto = texto.replace(secreto, "[redactado]")
    return texto


class _SqliteRun:
    def __init__(self, tracer: "SqliteTracer", corrida_id: int | None, secretos: tuple[str, ...]) -> None:
        self._tracer = tracer
        self._id = corrida_id
        self._secretos = secretos

    def tool(self, name: str, arguments: str, result: str, seconds: float) -> None:
        if self._id is None:
            return
        argumentos = _truncar(_redactar(arguments, self._secretos), MAX_ARGUMENTOS)
        resultado = _truncar(_redactar(result, self._secretos), MAX_RESULTADO)
        self._tracer._write(
            "INSERT INTO llamadas_tool (corrida_id, nombre, argumentos, resultado, duracion_ms) VALUES (?, ?, ?, ?, ?)",
            (self._id, name, argumentos, resultado, int(seconds * 1000)),
        )

    def finish(self, outcome: str) -> None:
        if self._id is None:
            return
        self._tracer._write(
            "UPDATE corridas SET desenlace = ?, duracion_ms = CAST((julianday('now') - julianday(created_at)) * 86400000 AS INTEGER) WHERE id = ?",
            (outcome, self._id),
        )


class SqliteTracer:
    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        try:
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        except Exception:
            log.warning("tracer no disponible: no se pudo abrir la base")
            self._conn = None

    def _write(self, sql: str, params: tuple) -> int | None:
        if self._conn is None:
            return None
        try:
            with self._lock:
                cur = self._conn.execute(sql, params)
                self._conn.commit()
                return cur.lastrowid
        except Exception:
            log.warning("tracer: escritura fallida")
            return None

    def start(self, cliente_hmac: str, secretos: tuple[str, ...] = ()) -> Run:
        corrida_id = self._write("INSERT INTO corridas (cliente_hmac) VALUES (?)", (cliente_hmac,))
        return _SqliteRun(self, corrida_id, secretos)

    def prune(self, retention_days: int) -> int:
        if self._conn is None:
            return 0
        try:
            with self._lock:
                limite = f"-{int(retention_days)} days"
                self._conn.execute("DELETE FROM llamadas_tool WHERE created_at < datetime('now', ?)", (limite,))
                cur = self._conn.execute("DELETE FROM corridas WHERE created_at < datetime('now', ?)", (limite,))
                self._conn.commit()
                return cur.rowcount
        except Exception:
            log.warning("tracer: poda fallida")
            return 0

    def derivo_reciente(self, cliente_hmac: str, segundos: int) -> bool:
        if self._conn is None:
            return False
        try:
            with self._lock:
                fila = self._conn.execute(
                    "SELECT 1 FROM corridas WHERE cliente_hmac = ? AND desenlace = 'derivado' "
                    "AND created_at >= datetime('now', ?) LIMIT 1",
                    (cliente_hmac, f"-{int(segundos)} seconds"),
                ).fetchone()
                return fila is not None
        except Exception:
            log.warning("tracer: consulta de derivacion fallida")
            return False


class PodaTrazas:
    def __init__(self, tracer: Tracer) -> None:
        self._tracer = tracer

    def prune(self, retention_days: int, max_turns_per_sender: int) -> int:
        return self._tracer.prune(retention_days)

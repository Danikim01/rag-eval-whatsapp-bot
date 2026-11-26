import dataclasses
import sqlite3

import pytest
from fastapi.testclient import TestClient

from business.agent.provider import AssistantMessage, ToolCall
from business.agent.tools_catalog import HANDOFF_REPEAT_NOTICE
from wabot import app as app_module
from wabot import rag_responder
from wabot.config import Settings
from wabot.privacidad import hmac_cliente
from wabot.store import MessageStore
from conftest import TEST_HMAC_KEY
from test_app import NOW, FakeClock, RecordingOwnerSender, make_settings, payload, post, text
from wabot.trazas import SqliteTracer

SENDER = "5491111111111"
OWNER = "5491100000000"


class FakeRetriever:
    def retrieve(self, question: str, k: int = 4) -> list:
        return []


def fake_generate(prompt: str) -> str:
    if "Clasificá el último mensaje" in prompt:
        return "answer"
    return "respuesta"


class ScriptedProvider:
    def __init__(self, tool_name: str = "buscar_info", arguments: dict | None = None):
        self.tool_name = tool_name
        self.arguments = arguments if arguments is not None else {"consulta": f"horarios de {SENDER}"}

    def chat(self, messages, tools):
        if any(m.get("role") == "tool" for m in messages):
            return AssistantMessage(f"Abrimos de 9 a 18, {SENDER}")
        return AssistantMessage("", [ToolCall(id="1", name=self.tool_name, arguments=self.arguments)])


class FailingProvider:
    def chat(self, messages, tools):
        raise ConnectionError("provider down")


@pytest.fixture
def real_responder(monkeypatch):
    monkeypatch.setenv("WABOT_AGENT", "1")
    monkeypatch.setattr(rag_responder, "build_generator", lambda: fake_generate)
    monkeypatch.setattr(rag_responder, "build_embedder", lambda: None)
    monkeypatch.setattr(rag_responder, "Retriever", lambda *a, **k: FakeRetriever())
    monkeypatch.setattr(rag_responder.chromadb, "EphemeralClient", lambda: None)

    def install(provider):
        monkeypatch.setattr(rag_responder, "build_tool_provider", lambda: provider)

    return install


def build_real(tmp_path, tracer, owner_sender=None, retry_delays=(0, 0)):
    settings: Settings = dataclasses.replace(make_settings(tmp_path), hmac_key=TEST_HMAC_KEY)
    store = MessageStore(settings.db_path)
    sent: list[tuple[str, str]] = []

    async def sender(to, body):
        sent.append((to, body))

    async def no_sleep(_):
        return None

    app = app_module.create_app(
        settings,
        sender=sender,
        store=store,
        tracer=tracer,
        retry_delays=retry_delays,
        sleep=no_sleep,
        clock=FakeClock(),
        owner_sender=owner_sender,
    )
    return TestClient(app), store, sent, settings


def filas(path: str, tabla: str) -> list[tuple]:
    with sqlite3.connect(path) as raw:
        return raw.execute(f"SELECT * FROM {tabla}").fetchall()


def celdas(path: str) -> list[str]:
    return [str(c) for tabla in ("corridas", "llamadas_tool") for fila in filas(path, tabla) for c in fila]


def test_message_leaves_corrida_with_hmac_and_no_wa_id(tmp_path, real_responder):
    real_responder(ScriptedProvider())
    path = str(tmp_path / "t.db")
    client, _, sent, _ = build_real(tmp_path, SqliteTracer(path))
    post(client, payload(text("w1", body="a que hora abren")))
    corridas = filas(path, "corridas")
    assert len(corridas) == 1
    assert corridas[0][1] == hmac_cliente(TEST_HMAC_KEY, SENDER)
    assert corridas[0][4] == "respondido"
    assert len(filas(path, "llamadas_tool")) == 1
    assert not any(SENDER in c for c in celdas(path))
    assert sent


def test_default_tracer_is_sqlite_on_settings_db(tmp_path, real_responder):
    real_responder(ScriptedProvider())
    settings = dataclasses.replace(make_settings(tmp_path), hmac_key=TEST_HMAC_KEY)

    async def sender(to, body):
        return None

    app = app_module.create_app(settings, sender=sender, store=MessageStore(settings.db_path), clock=FakeClock())
    post(TestClient(app), payload(text("w1")))
    assert len(filas(settings.db_path, "corridas")) == 1


def test_pruner_in_lifespan_removes_old_traces_and_keeps_recent(tmp_path, real_responder):
    real_responder(ScriptedProvider())
    path = str(tmp_path / "t.db")
    tracer = SqliteTracer(path)
    tracer.start("viejo").finish("respondido")
    tracer.start("reciente").finish("respondido")
    with sqlite3.connect(path) as raw:
        raw.execute("UPDATE corridas SET created_at = datetime('now', '-31 days') WHERE cliente_hmac = 'viejo'")
    client, _, _, _ = build_real(tmp_path, tracer)
    with client:
        pass
    assert [f[1] for f in filas(path, "corridas")] == ["reciente"]


def test_persistent_failure_traces_each_attempt_and_notifies_once(tmp_path, real_responder):
    real_responder(FailingProvider())
    path = str(tmp_path / "t.db")
    owner = RecordingOwnerSender()
    client, store, sent, _ = build_real(tmp_path, SqliteTracer(path), owner_sender=owner)
    store.touch_inbound(OWNER, NOW)
    post(client, payload(text("w1", body="quiero stock")))
    assert sent == [(SENDER, app_module.PROVIDER_ERROR_NOTICE)]
    assert len(owner.texts) == 1
    corridas = filas(path, "corridas")
    assert len(corridas) == app_module.MAX_ATTEMPTS
    assert {c[4] for c in corridas} == {"error"}
    assert not any(SENDER in c for c in celdas(path))


def test_broken_tracer_gives_same_response_and_message_is_processed(tmp_path, real_responder):
    real_responder(ScriptedProvider())
    (tmp_path / "ok").mkdir()
    client_ok, _, sent_ok, _ = build_real(tmp_path / "ok", SqliteTracer(str(tmp_path / "ok" / "t.db")))
    post(client_ok, payload(text("w1")))
    (tmp_path / "roto").mkdir()
    roto = SqliteTracer(str(tmp_path / "no" / "existe" / "t.db"))
    client, store, sent, settings = build_real(tmp_path / "roto", roto)
    post(client, payload(text("w1")))
    assert sent == sent_ok
    assert sent
    with sqlite3.connect(settings.db_path) as raw:
        estados = raw.execute("SELECT estado FROM mensajes").fetchall()
    assert estados == [("procesado",)]


def test_derivation_is_limited_to_one_per_hour_and_survives_restart(tmp_path, real_responder):
    path = str(tmp_path / "t.db")
    real_responder(ScriptedProvider("derivar_a_humano", {"motivo": "bordado con logo"}))
    client, _, sent, _ = build_real(tmp_path, SqliteTracer(path))
    post(client, payload(text("w1", body="quiero bordar mi logo")))
    assert [c[4] for c in filas(path, "corridas")] == ["derivado"]
    client2, _, sent2, _ = build_real(tmp_path, SqliteTracer(path))
    post(client2, payload(text("w2", body="y tambien otro bordado")))
    spans = [s[4] for s in filas(path, "llamadas_tool")]
    assert HANDOFF_REPEAT_NOTICE in spans
    assert len(sent) == 1 and len(sent2) == 1


def test_triage_handoff_sends_link_once_then_notice_and_is_traced(tmp_path, real_responder, monkeypatch):
    def handoff_generate(prompt: str) -> str:
        return "handoff" if "Clasificá el último mensaje" in prompt else "respuesta"

    real_responder(ScriptedProvider())
    monkeypatch.setattr(rag_responder, "build_generator", lambda: handoff_generate)
    path = str(tmp_path / "t.db")
    client, _, sent, _ = build_real(tmp_path, SqliteTracer(path))
    post(client, payload(text("w1", body="me derivas con una persona?")))
    post(client, payload(text("w2", body="me derivas con una persona?")))
    assert "wa.me" in sent[0][1]
    assert "wa.me" not in sent[1][1]
    assert [c[4] for c in filas(path, "corridas")] == ["derivado", "respondido"]
    assert not any(SENDER in c for c in celdas(path))

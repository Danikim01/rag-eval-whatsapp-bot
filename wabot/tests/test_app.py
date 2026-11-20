import hashlib
import hmac
import json
import logging

from fastapi.testclient import TestClient

from modamayor.respuesta import Respuesta
from wabot import app as app_module
from wabot.config import Settings
from wabot.store import MessageStore
from wabot.whatsapp import extract_text_messages

NOW = 1_700_000_000.0


class FakeClock:
    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now


def make_settings(tmp_path):
    return Settings("v", "s", "tok", "PNID", "v0.0", str(tmp_path / "a.db"), "5491100000000")


def payload(*messages):
    return {"entry": [{"changes": [{"field": "messages", "value": {"messages": list(messages)}}]}]}


def text(message_id, sender="5491111111111", timestamp=None, body="hola"):
    message = {"from": sender, "id": message_id, "type": "text", "text": {"body": body}}
    if timestamp is not None:
        message["timestamp"] = str(int(timestamp))
    return message


def post(client, data):
    body = json.dumps(data).encode()
    sig = "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": sig})


def build(tmp_path, clock=None, responder=None):
    settings = make_settings(tmp_path)
    store = MessageStore(settings.db_path)
    sent = []

    async def sender(to, body):
        sent.append((to, body))

    app = app_module.create_app(
        settings,
        sender=sender,
        store=store,
        responder=responder or (lambda q, h, c: Respuesta("buenas")),
        clock=clock or FakeClock(),
    )
    return TestClient(app), store, sent


def test_extract_text_messages_reads_meta_timestamp():
    found = extract_text_messages(payload(text("w1", timestamp=NOW)))
    assert found[0].timestamp == NOW
    assert extract_text_messages(payload(text("w2")))[0].timestamp is None


def test_reply_goes_to_the_number_that_asked(tmp_path):
    client, _, sent = build(tmp_path)
    post(client, payload(text("w1", sender="5491111111111"), text("w2", sender="5492222222222")))
    assert sorted(sent) == [("5491111111111", "buenas"), ("5492222222222", "buenas")]


def test_stale_message_on_arrival_gets_no_reply(tmp_path):
    client, store, sent = build(tmp_path)
    post(client, payload(text("w1", timestamp=NOW - app_module.STALE_ON_ARRIVAL_SECONDS - 1)))
    assert sent == []
    assert store.pending() == []
    assert not store.is_done("w1")


def test_fresh_message_with_meta_timestamp_is_answered(tmp_path):
    client, _, sent = build(tmp_path)
    post(client, payload(text("w1", timestamp=NOW - 5)))
    assert sent == [("5491111111111", "buenas")]


def test_answer_discarded_when_it_takes_longer_than_the_deadline(tmp_path):
    clock = FakeClock()

    def slow(q, h, c):
        clock.now += app_module.ANSWER_DEADLINE_SECONDS + 1
        return Respuesta("tarde")

    client, store, sent = build(tmp_path, clock=clock, responder=slow)
    post(client, payload(text("w1", timestamp=NOW)))
    assert sent == []
    assert store.pending() == []
    assert not store.is_done("w1")


def test_burst_from_one_sender_is_rate_limited_and_notified_once(tmp_path):
    calls = []

    def responder(q, h, c):
        calls.append(q)
        return Respuesta("buenas")

    client, _, sent = build(tmp_path, responder=responder)
    burst = [text(f"w{i}", body=f"m{i}") for i in range(9)]
    post(client, payload(*burst))
    assert len(calls) == app_module.RATE_LIMIT_MESSAGES
    notices = [s for s in sent if s[1] == app_module.RATE_LIMIT_NOTICE]
    assert len(notices) == 1
    assert notices[0][0] == "5491111111111"


def test_rate_limit_does_not_affect_other_senders(tmp_path):
    client, _, sent = build(tmp_path)
    post(client, payload(*[text(f"w{i}") for i in range(9)]))
    post(client, payload(text("x1", sender="5493333333333")))
    assert ("5493333333333", "buenas") in sent


def test_inbound_log_has_type_id_and_timestamp_but_no_content_or_number(tmp_path, caplog):
    client, _, _ = build(tmp_path)
    with caplog.at_level(logging.INFO, logger="wabot"):
        post(client, payload(text("w1", sender="5491111111111", timestamp=NOW - 3, body="secreto")))
    inbound = [r.getMessage() for r in caplog.records if r.getMessage().startswith("inbound")]
    assert len(inbound) == 1
    assert "type=text" in inbound[0]
    assert "message_id=w1" in inbound[0]
    assert f"ts={int(NOW - 3)}" in inbound[0]
    assert "secreto" not in inbound[0]
    assert "5491111111111" not in inbound[0]


def test_recovery_window_is_minutes_not_hours(tmp_path):
    import sqlite3

    settings = make_settings(tmp_path)
    store = MessageStore(settings.db_path)
    store.enqueue("old", "5491111111111", "hola")
    with sqlite3.connect(settings.db_path) as raw:
        raw.execute("UPDATE inbox SET created_at = datetime('now', '-1 hours')")
    sent = []

    async def sender(to, body):
        sent.append((to, body))

    app = app_module.create_app(settings, sender=sender, store=store, responder=lambda q, h, c: Respuesta("x"))
    with TestClient(app):
        pass
    assert sent == []
    assert store.pending() == []


def payload_for(phone_number_id, *messages):
    return {
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {"metadata": {"phone_number_id": phone_number_id}, "messages": list(messages)},
                    }
                ]
            }
        ]
    }


def test_event_for_another_phone_number_gets_no_reply_and_is_not_stored(tmp_path):
    client, store, sent = build(tmp_path)
    post(client, payload_for("OTHER", text("w1", body="Quiero un corte mañana a las 17")))
    assert sent == []
    assert store.pending() == []
    assert store.recent("5491111111111", 5) == []


def test_event_for_own_phone_number_is_answered(tmp_path):
    client, _, sent = build(tmp_path)
    post(client, payload_for("PNID", text("w1")))
    assert sent == [("5491111111111", "buenas")]


def test_foreign_phone_number_is_logged_without_content(tmp_path, caplog):
    client, _, _ = build(tmp_path)
    with caplog.at_level(logging.WARNING, logger="wabot"):
        post(client, payload_for("OTHER", text("w1", body="secreto")))
    dropped = [r.getMessage() for r in caplog.records if "foreign phone_number_id" in r.getMessage()]
    assert len(dropped) == 1
    assert "secreto" not in dropped[0]


def test_responder_receives_the_sender_as_conversation(tmp_path):
    seen = []

    def responder(q, h, c):
        seen.append(c)
        return Respuesta("buenas")

    client, _, _ = build(tmp_path, responder=responder)
    post(client, payload(text("w1"), text("w2", sender="5493333333333")))
    assert sorted(seen) == ["5491111111111", "5493333333333"]


def build_with(tmp_path, responder, sender=None, typing_sender=None, retry_delays=(0, 0), typing_refresh=None):
    settings = make_settings(tmp_path)
    store = MessageStore(settings.db_path)
    sent = []

    async def default_sender(to, body):
        sent.append((to, body))

    async def no_sleep(_):
        return None

    app = app_module.create_app(
        settings,
        sender=sender or default_sender,
        store=store,
        responder=responder,
        typing_sender=typing_sender,
        retry_delays=retry_delays,
        sleep=no_sleep,
        clock=FakeClock(),
        **({} if typing_refresh is None else {"typing_refresh_seconds": typing_refresh}),
    )
    return TestClient(app), store, sent


def test_typing_indicator_fires_with_message_id_before_responder(tmp_path):
    order = []

    async def typing(message_id):
        order.append(("typing", message_id))

    def responder(q, h, c):
        order.append(("respond", None))
        return Respuesta("buenas")

    client, _, _ = build_with(tmp_path, responder, typing_sender=typing)
    post(client, payload(text("w1")))
    assert order == [("typing", "w1"), ("respond", None)]


def test_typing_failure_does_not_block_the_reply(tmp_path):
    async def typing(message_id):
        raise RuntimeError("meta down")

    client, store, sent = build_with(tmp_path, lambda q, h, c: Respuesta("buenas"), typing_sender=typing)
    post(client, payload(text("w1")))
    assert sent == [("5491111111111", "buenas")]
    assert store.is_done("w1")


def test_typing_indicator_is_refreshed_while_the_responder_is_slow(tmp_path):
    import time as _time

    calls = []

    async def typing(message_id):
        calls.append(message_id)

    def slow(q, h, c):
        _time.sleep(0.2)
        return Respuesta("buenas")

    client, _, sent = build_with(tmp_path, slow, typing_sender=typing, typing_refresh=0.03)
    post(client, payload(text("w1")))
    assert sent == [("5491111111111", "buenas")]
    assert len(calls) >= 3
    assert set(calls) == {"w1"}
    settled = len(calls)
    _time.sleep(0.1)
    assert len(calls) == settled


def test_typing_refresh_failures_do_not_break_the_reply(tmp_path):
    import time as _time

    calls = []

    async def typing(message_id):
        calls.append(message_id)
        raise RuntimeError("meta down")

    def slow(q, h, c):
        _time.sleep(0.1)
        return Respuesta("buenas")

    client, store, sent = build_with(tmp_path, slow, typing_sender=typing, typing_refresh=0.02)
    post(client, payload(text("w1")))
    assert sent == [("5491111111111", "buenas")]
    assert store.is_done("w1")
    assert len(calls) >= 2


def test_typing_refresh_does_not_fire_for_a_fast_reply(tmp_path):
    calls = []

    async def typing(message_id):
        calls.append(message_id)

    client, _, _ = build_with(tmp_path, lambda q, h, c: Respuesta("buenas"), typing_sender=typing, typing_refresh=5)
    post(client, payload(text("w1")))
    assert calls == ["w1"]


def test_transient_failure_is_retried_in_process(tmp_path):
    calls = []

    def flaky(q, h, c):
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("ollama down")
        return Respuesta("buenas")

    client, store, sent = build_with(tmp_path, flaky)
    post(client, payload(text("w1")))
    assert len(calls) == 3
    assert sent == [("5491111111111", "buenas")]
    assert store.is_done("w1")
    assert store.pending() == []


def test_persistent_failure_stops_after_max_attempts_and_is_not_pending(tmp_path):
    calls = []

    def boom(q, h, c):
        calls.append(1)
        raise ConnectionError("down")

    client, store, sent = build_with(tmp_path, boom)
    post(client, payload(text("w1")))
    assert len(calls) == app_module.MAX_ATTEMPTS
    assert sent == []
    assert store.pending() == []

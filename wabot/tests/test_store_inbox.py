import sqlite3

from wabot.store import MessageStore


def make(tmp_path):
    return MessageStore(str(tmp_path / "i.db"))


def test_enqueue_persists_message_as_pending(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    assert store.pending() == [("w1", "111", "hola")]


def test_enqueue_is_idempotent(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.enqueue("w1", "111", "hola")
    assert len(store.pending()) == 1


def test_pending_survives_reopen(tmp_path):
    make(tmp_path).enqueue("w1", "111", "hola")
    assert make(tmp_path).pending() == [("w1", "111", "hola")]


def test_complete_marks_done_and_stores_both_turns(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.complete("w1", "111", "hola", "buenas")
    assert store.pending() == []
    assert store.is_done("w1")
    assert store.recent("111", 10) == [("user", "hola"), ("assistant", "buenas")]


def test_is_done_false_for_unknown_and_pending(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    assert not store.is_done("w1")
    assert not store.is_done("nope")


def test_pending_is_ordered_by_arrival(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "a")
    store.enqueue("w2", "222", "b")
    assert [m for m, _, _ in store.pending()] == ["w1", "w2"]


def test_record_failure_marks_dead_after_max_attempts(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.record_failure("w1", max_attempts=2)
    assert len(store.pending()) == 1
    store.record_failure("w1", max_attempts=2)
    assert store.pending() == []


def test_pending_marks_stale_messages_failed(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    with sqlite3.connect(str(tmp_path / "i.db")) as raw:
        raw.execute("UPDATE mensajes SET created_at = datetime('now', '-25 hours')")
    assert store.pending(max_age_hours=24) == []
    assert estado(tmp_path, "w1") == "fallido"


def estado(tmp_path, message_id):
    with sqlite3.connect(str(tmp_path / "i.db")) as raw:
        row = raw.execute("SELECT estado FROM mensajes WHERE message_id = ?", (message_id,)).fetchone()
    return row[0] if row else None


def rows(tmp_path, message_id):
    with sqlite3.connect(str(tmp_path / "i.db")) as raw:
        return raw.execute("SELECT COUNT(*) FROM mensajes WHERE message_id = ?", (message_id,)).fetchone()[0]


def test_enqueue_creates_recibido(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    assert estado(tmp_path, "w1") == "recibido"


def test_complete_sets_procesado_and_stores_reply(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.complete("w1", "111", "hola", "buenas")
    assert estado(tmp_path, "w1") == "procesado"
    assert rows(tmp_path, "w1") == 1


def test_failure_at_max_attempts_sets_fallido(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.record_failure("w1", max_attempts=2)
    assert estado(tmp_path, "w1") == "recibido"
    store.record_failure("w1", max_attempts=2)
    assert estado(tmp_path, "w1") == "fallido"


def test_repeated_wamid_keeps_single_row_and_does_not_reprocess(tmp_path):
    store = make(tmp_path)
    assert store.enqueue("w1", "111", "hola")
    store.complete("w1", "111", "hola", "buenas")
    assert not store.enqueue("w1", "111", "hola")
    assert rows(tmp_path, "w1") == 1
    assert store.pending() == []
    assert estado(tmp_path, "w1") == "procesado"


def test_release_deletes_row(tmp_path):
    store = make(tmp_path)
    store.enqueue("w1", "111", "hola")
    store.release("w1")
    assert rows(tmp_path, "w1") == 0


def test_claim_is_exclusive_until_released(tmp_path):
    store = make(tmp_path)
    assert store.claim("u1")
    assert not store.claim("u1")
    store.release("u1")
    assert store.claim("u1")


def test_claim_is_not_pending_and_not_history(tmp_path):
    store = make(tmp_path)
    store.claim("u1")
    assert store.pending() == []
    assert store.recent("", 10) == []


def test_complete_after_claim_fills_the_same_row(tmp_path):
    store = make(tmp_path)
    store.claim("u1")
    store.complete("u1", "111", "ajuste", "listo")
    assert rows(tmp_path, "u1") == 1
    assert store.recent("111", 10) == [("user", "ajuste"), ("assistant", "listo")]


def test_prune_deletes_old_rows_and_keeps_recent(tmp_path):
    store = make(tmp_path)
    store.enqueue("old", "111", "x")
    store.complete("old", "111", "x", "y")
    store.enqueue("new", "111", "z")
    store.complete("new", "111", "z", "w")
    with sqlite3.connect(str(tmp_path / "i.db")) as raw:
        raw.execute("UPDATE mensajes SET created_at = datetime('now', '-40 days') WHERE message_id = 'old'")
    store.prune(retention_days=30, max_turns_per_sender=100)
    assert store.recent("111", 10) == [("user", "z"), ("assistant", "w")]
    assert not store.is_done("old")
    assert store.is_done("new")


def test_prune_caps_messages_per_sender_keeping_newest(tmp_path):
    store = make(tmp_path)
    for i in range(10):
        store.enqueue(f"w{i}", "111", f"m{i}")
        store.complete(f"w{i}", "111", f"m{i}", f"r{i}")
    store.enqueue("o1", "222", "other")
    store.complete("o1", "222", "other", "ro")
    store.prune(retention_days=30, max_turns_per_sender=3)
    assert store.recent("111", 10) == [
        ("user", "m7"),
        ("assistant", "r7"),
        ("user", "m8"),
        ("assistant", "r8"),
        ("user", "m9"),
        ("assistant", "r9"),
    ]
    assert store.recent("222", 10) == [("user", "other"), ("assistant", "ro")]


def test_prune_deletes_old_claims(tmp_path):
    store = make(tmp_path)
    store.claim("u1")
    with sqlite3.connect(str(tmp_path / "i.db")) as raw:
        raw.execute("UPDATE mensajes SET created_at = datetime('now', '-40 days')")
    store.prune(retention_days=30, max_turns_per_sender=100)
    assert store.claim("u1")


def test_prune_cap_keeps_recent_claims(tmp_path):
    store = make(tmp_path)
    for i in range(5):
        store.claim(f"u{i}")
    store.prune(retention_days=30, max_turns_per_sender=1)
    assert not store.claim("u0")

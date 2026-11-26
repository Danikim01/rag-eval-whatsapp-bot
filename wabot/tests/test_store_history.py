from wabot.store import MessageStore


def make(tmp_path):
    return MessageStore(str(tmp_path / "h.db"))


def turn(store, message_id, wa_id, text, reply):
    store.enqueue(message_id, wa_id, text)
    store.complete(message_id, wa_id, text, reply)


def test_recent_returns_chronological_role_text_pairs(tmp_path):
    store = make(tmp_path)
    turn(store, "w1", "111", "hola", "buenas")
    turn(store, "w2", "111", "precio?", "10 lucas")
    assert store.recent("111", 10) == [
        ("user", "hola"),
        ("assistant", "buenas"),
        ("user", "precio?"),
        ("assistant", "10 lucas"),
    ]


def test_recent_limits_to_last_n_entries(tmp_path):
    store = make(tmp_path)
    for i in range(5):
        turn(store, f"w{i}", "111", f"m{i}", f"r{i}")
    assert store.recent("111", 2) == [("user", "m4"), ("assistant", "r4")]
    assert store.recent("111", 3) == [("assistant", "r3"), ("user", "m4"), ("assistant", "r4")]


def test_recent_is_isolated_per_sender(tmp_path):
    store = make(tmp_path)
    turn(store, "w1", "111", "a", "ra")
    turn(store, "w2", "222", "b", "rb")
    assert store.recent("111", 10) == [("user", "a"), ("assistant", "ra")]
    assert store.recent("333", 10) == []


def test_recent_ignores_unprocessed_messages(tmp_path):
    store = make(tmp_path)
    turn(store, "w1", "111", "a", "ra")
    store.enqueue("w2", "111", "b")
    assert store.recent("111", 10) == [("user", "a"), ("assistant", "ra")]


def test_history_survives_reopen(tmp_path):
    turn(make(tmp_path), "w1", "111", "hola", "buenas")
    assert make(tmp_path).recent("111", 10) == [("user", "hola"), ("assistant", "buenas")]

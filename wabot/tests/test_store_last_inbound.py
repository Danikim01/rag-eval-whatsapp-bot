from wabot.store import MessageStore


def test_last_inbound_unknown_is_none(tmp_path):
    assert MessageStore(str(tmp_path / "s.db")).last_inbound("111") is None


def test_touch_keeps_the_latest_and_persists(tmp_path):
    path = str(tmp_path / "s.db")
    store = MessageStore(path)
    store.touch_inbound("111", 100.0)
    store.touch_inbound("111", 200.0)
    store.touch_inbound("111", 150.0)
    assert MessageStore(path).last_inbound("111") == 200.0
    assert store.last_inbound("222") is None

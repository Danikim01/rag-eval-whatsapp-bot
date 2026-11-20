from wabot.limiter import Verdict, SlidingWindowLimiter


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def make(clock, max_events=5, window=10.0):
    return SlidingWindowLimiter(max_events, window, clock)


def test_allows_up_to_max_events_in_window():
    clock = FakeClock()
    limiter = make(clock)
    assert [limiter.check("a") for _ in range(5)] == [Verdict.ALLOW] * 5


def test_excess_is_dropped_with_a_single_notice_per_window():
    clock = FakeClock()
    limiter = make(clock)
    for _ in range(5):
        limiter.check("a")
    assert limiter.check("a") == Verdict.NOTIFY
    assert limiter.check("a") == Verdict.DROP
    assert limiter.check("a") == Verdict.DROP


def test_window_slides_and_allows_again():
    clock = FakeClock()
    limiter = make(clock)
    for _ in range(6):
        limiter.check("a")
    clock.now += 10.5
    assert limiter.check("a") == Verdict.ALLOW


def test_notice_is_sent_again_in_a_later_window():
    clock = FakeClock()
    limiter = make(clock)
    for _ in range(6):
        limiter.check("a")
    clock.now += 10.5
    for _ in range(5):
        assert limiter.check("a") == Verdict.ALLOW
    assert limiter.check("a") == Verdict.NOTIFY


def test_dropped_messages_do_not_extend_the_block():
    clock = FakeClock()
    limiter = make(clock)
    for _ in range(5):
        limiter.check("a")
    for _ in range(50):
        limiter.check("a")
    clock.now += 10.5
    assert limiter.check("a") == Verdict.ALLOW


def test_senders_are_independent():
    clock = FakeClock()
    limiter = make(clock)
    for _ in range(6):
        limiter.check("a")
    assert limiter.check("b") == Verdict.ALLOW

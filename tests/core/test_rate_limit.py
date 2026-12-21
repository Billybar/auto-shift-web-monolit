# tests/core/test_rate_limit.py
import pytest

from app.core import rate_limit
from app.core.rate_limit import SlidingWindowLimiter


@pytest.fixture
def clock(monkeypatch):
    """A fake time.monotonic the test moves by hand."""
    now = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    return now


def test_allows_up_to_the_limit_then_refuses(clock):
    limiter = SlidingWindowLimiter(3, 60)

    assert [limiter.hit("a") for _ in range(3)] == [True, True, True]
    assert limiter.blocked("a")
    assert limiter.hit("a") is False
    # A refused hit records nothing, so the key isn't pushed further out
    assert len(limiter._events["a"]) == 3


def test_blocked_records_nothing(clock):
    limiter = SlidingWindowLimiter(1, 60)

    assert not limiter.blocked("a")
    assert not limiter.blocked("a")
    assert limiter.hit("a")


def test_allows_again_once_the_window_passes(clock):
    limiter = SlidingWindowLimiter(2, 60)
    limiter.hit("a")
    clock[0] += 30
    limiter.hit("a")
    assert limiter.blocked("a")

    # The first event leaves the window, the second is still in it
    clock[0] += 31
    assert not limiter.blocked("a")
    assert limiter.hit("a")
    assert limiter.blocked("a")


def test_reset_forgets_a_key(clock):
    limiter = SlidingWindowLimiter(1, 60)
    limiter.hit("a")

    limiter.reset("a")

    assert not limiter.blocked("a")
    limiter.reset("never-seen")  # no error


def test_keys_do_not_affect_each_other(clock):
    limiter = SlidingWindowLimiter(1, 60)
    limiter.hit("a")

    assert limiter.blocked("a")
    assert not limiter.blocked("b")
    assert limiter.hit("b")


def test_keys_with_no_recent_events_are_dropped(clock):
    limiter = SlidingWindowLimiter(5, 60)
    limiter.hit("a")
    limiter.hit("b")
    assert len(limiter) == 2

    clock[0] += 61
    limiter.blocked("a")

    assert len(limiter) == 1
    limiter.clear()
    assert len(limiter) == 0

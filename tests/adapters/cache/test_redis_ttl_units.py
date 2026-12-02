"""A stub client stands in for Redis, so these tests run in the core suite.

`PTTL` returns milliseconds. `get_ttl` divides the answer by 1000 and returns
seconds, like the memory cache and the rest of the port. Two `PTTL` answers are flags:
`-1` means the key has no expiry, and `-2` means the key does not exist.
`get_ttl` returns `math.inf` for `-1` and `None` for `-2`.
"""

from __future__ import annotations

import math

import pytest

from protean.adapters.cache.redis import RedisCache

pytestmark = pytest.mark.no_test_domain


class _StubClient:
    def __init__(self, answer: int) -> None:
        self._answer = answer

    def pttl(self, key: str) -> int:
        return self._answer


@pytest.fixture
def cache_with(monkeypatch):
    def _build(pttl_answer: int) -> RedisCache:
        # `_client` is a property, so the stub goes on the class.
        monkeypatch.setattr(
            RedisCache,
            "_client",
            property(lambda self: _StubClient(pttl_answer)),
        )
        return RedisCache.__new__(RedisCache)

    return _build


class TestGetTTLUnits:
    @pytest.mark.parametrize(
        ("milliseconds", "expected_seconds"),
        [(45_000, 45.0), (300_000, 300.0), (1_500, 1.5), (0, 0.0)],
    )
    def test_a_duration_is_converted_to_seconds(
        self, cache_with, milliseconds, expected_seconds
    ):
        assert cache_with(milliseconds).get_ttl("k") == pytest.approx(expected_seconds)


class TestRedisSentinelsAreTranslated:
    def test_no_expiry_sentinel_becomes_math_inf(self, cache_with):
        assert cache_with(-1).get_ttl("k") == math.inf

    def test_absent_key_sentinel_becomes_none(self, cache_with):
        assert cache_with(-2).get_ttl("k") is None

    def test_a_sentinel_is_not_mistaken_for_an_imminent_expiry(self, cache_with):
        """Dividing would give -0.001 and -0.002, which any `ttl < 1` check misreads (#1392)."""
        assert cache_with(-1).get_ttl("k") == math.inf
        assert cache_with(-2).get_ttl("k") is None

    def test_an_unexpected_negative_raises(self, cache_with):
        # Redis `PTTL` returns only -2, -1 or a duration. Any other negative
        # comes from a broken client, and scaling it would give a near-zero TTL.
        with pytest.raises(ValueError, match="Unexpected PTTL value"):
            cache_with(-3).get_ttl("k")


class _RecordingClient:
    def __init__(self) -> None:
        self.milliseconds: list[int] = []

    def psetex(self, key: str, ttl_ms: int, value: str) -> None:
        self.milliseconds.append(ttl_ms)

    def pexpire(self, key: str, ttl_ms: int) -> None:
        self.milliseconds.append(ttl_ms)


@pytest.fixture
def recording_cache(monkeypatch):
    client = _RecordingClient()
    monkeypatch.setattr(RedisCache, "_client", property(lambda self: client))
    return RedisCache.__new__(RedisCache), client


class TestATTLIsSentInWholeMilliseconds:
    """Redis rejects a `PSETEX` of 0 ms, and a `PEXPIRE` of 0 ms deletes the key."""

    @pytest.mark.parametrize(
        ("seconds", "milliseconds"), [(0.0004, 1), (0.0015, 2), (60, 60_000)]
    )
    def test_put_rounds_up(self, recording_cache, seconds, milliseconds):
        cache, client = recording_cache
        cache.put("k", {"a": 1}, seconds)
        assert client.milliseconds == [milliseconds]

    @pytest.mark.parametrize(
        ("seconds", "milliseconds"), [(0.0004, 1), (0.0015, 2), (60, 60_000)]
    )
    def test_set_ttl_rounds_up(self, recording_cache, seconds, milliseconds):
        cache, client = recording_cache
        cache.set_ttl("k", seconds)
        assert client.milliseconds == [milliseconds]

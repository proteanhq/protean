"""A stub client stands in for Redis, so these tests run in the core suite.

Redis has no native ordering, so `keys_matching` collects every matching key
with `scan_iter`, dedupes, sorts the raw bytes ascending, then decodes them as
UTF-8.
`TestGetAllReturnsEveryMatchInKeyOrder` in
`tests/conformance/cache/test_key_patterns.py` checks the same contract against
a live Redis when the conformance suite runs on Redis.
"""

import fnmatch

import pytest

from protean.adapters.cache.redis import RedisCache
from protean.core.projection import BaseProjection
from protean.domain import Domain
from protean.fields import Identifier, String

pytestmark = pytest.mark.no_test_domain


class CacheEntry(BaseProjection):
    key: Identifier(identifier=True)
    value: String(required=True)


def _encoded(key: str | bytes) -> bytes:
    return key if isinstance(key, bytes) else key.encode()


class _StubClient:
    """A dict-backed stand-in for the Redis client calls of `put`, `get` and `keys_matching`.

    The stub returns keys and values as `bytes`, as redis-py does without
    `decode_responses`. The test then runs the same bytes sort as the live
    adapter. `scan_iter` yields keys in insertion order. The order assertion then
    fails for a `keys_matching` that skips the sort.
    """

    def __init__(self) -> None:
        self._store: dict[bytes, bytes] = {}

    def ping(self) -> bool:
        return True

    def psetex(self, key: str, ttl_ms: int, value: str) -> None:
        self._store[_encoded(key)] = value.encode()

    def scan_iter(self, match: str | None = None):
        for key in self._store:
            if match is None or fnmatch.fnmatchcase(key.decode("latin-1"), match):
                yield key

    def get(self, key: str | bytes) -> bytes | None:
        return self._store.get(_encoded(key))


def _install(monkeypatch, stub):
    monkeypatch.setattr(RedisCache, "_client", property(lambda self: stub))

    domain = Domain(name="Test")
    domain.config["caches"]["default"] = {
        "provider": "redis",
        "URI": "redis://localhost:6379/6",
        "TTL": 300,
    }
    domain.register(CacheEntry)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def cache(monkeypatch):
    domain = _install(monkeypatch, _StubClient())
    with domain.domain_context():
        yield domain.cache_for(CacheEntry)
    domain.close()


PATTERN = "cache_entry:::*"
COUNT = 20
# As strings and bytes, `k10` sorts before `k2`. The sorted order then differs
# from the k0 to k19 insertion order of the stub.
EXPECTED_ORDER = sorted(f"k{i}" for i in range(COUNT))


def _load(cache):
    for i in range(COUNT):
        cache.add(CacheEntry(key=f"k{i}", value=str(i)))


def test_keys_matching_returns_every_match_in_key_order_as_str(cache):
    _load(cache)

    keys = cache._adapter.keys_matching(PATTERN)

    assert keys == [f"cache_entry:::{key}" for key in EXPECTED_ORDER]
    assert all(isinstance(key, str) for key in keys)


def test__get_all_returns_every_match_in_key_order(cache):
    _load(cache)

    results = cache._get_all(PATTERN)

    assert [entry.key for entry in results] == EXPECTED_ORDER


def test_keys_matching_sorts_non_ascii_keys_by_code_point(cache):
    adapter = cache._adapter
    for key in ["k:::é", "k:::z", "k:::a", "k:::日"]:
        adapter.put(key, {"key": key}, 60.0)

    # UTF-8 byte order is code-point order. The byte sort therefore gives the
    # order of the `str` sort in the memory adapter.
    assert adapter.keys_matching("k:::*") == sorted(
        ["k:::é", "k:::z", "k:::a", "k:::日"]
    )


def test_a_key_that_is_not_utf8_raises(monkeypatch):
    # The `Cache` service writes every key as a `str`. A key that does not
    # decode came from another client. `keys_matching` raises on such a key
    # instead of mangling it.
    stub = _StubClient()
    stub._store[b"cache_entry:::\xff"] = b"{}"
    domain = _install(monkeypatch, stub)
    try:
        with domain.domain_context():
            adapter = domain.caches["default"]._adapter

            with pytest.raises(UnicodeDecodeError):
                adapter.keys_matching(PATTERN)
    finally:
        domain.close()


class _DuplicatingStub(_StubClient):
    """A stub whose `scan_iter` yields the first matching key twice.

    Redis documents that `SCAN` can return an element more than once in a full
    iteration, on rehashing or concurrent writes. `scan_iter` inherits that.
    The stub covers the dedup in `keys_matching` and `count_matching` in the core
    suite.
    """

    def scan_iter(self, match=None):
        keys = list(super().scan_iter(match=match))
        if keys:
            yield keys[0]
        yield from keys


def test_scan_returning_a_key_twice_is_deduplicated(monkeypatch):
    domain = _install(monkeypatch, _DuplicatingStub())
    try:
        with domain.domain_context():
            cache = domain.cache_for(CacheEntry)
            cache.add(CacheEntry(key="k0", value="0"))
            cache.add(CacheEntry(key="k1", value="1"))

            # Without dedup the result would be [k0, k0, k1].
            assert cache._adapter.keys_matching(PATTERN) == [
                "cache_entry:::k0",
                "cache_entry:::k1",
            ]
            assert [entry.key for entry in cache._get_all(PATTERN)] == ["k0", "k1"]
    finally:
        domain.close()


def test_count_deduplicates_a_key_scan_returns_twice(monkeypatch):
    domain = _install(monkeypatch, _DuplicatingStub())
    try:
        with domain.domain_context():
            cache = domain.cache_for(CacheEntry)
            cache.add(CacheEntry(key="k0", value="0"))
            cache.add(CacheEntry(key="k1", value="1"))

            # `scan_iter` yields k0 twice. Without dedup `count` returns 3 and
            # disagrees with the two distinct keys `keys_matching` returns.
            assert cache.count(PATTERN) == 2
    finally:
        domain.close()

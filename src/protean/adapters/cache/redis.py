"""Cache adapter for Redis."""

import json
import logging
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import redis
from typing_extensions import override

from protean.port.cache import (
    CacheCapabilities,
    CacheEntry,
    CacheHealth,
    CachePatternPort,
    CachePort,
    CacheTTLPort,
)

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def _milliseconds(ttl: float) -> int:
    """Convert `ttl` seconds to whole milliseconds, rounded up to at least 1.

    Redis rejects a `PSETEX` of 0 ms, and a `PEXPIRE` of 0 ms deletes the key.
    """
    return max(1, math.ceil(ttl * 1000))


class RedisCache(CacheTTLPort, CachePatternPort):
    """Cache adapter that keeps its entries in a Redis server.

    These config keys go to the Redis connection pool:

    - ``max_connections``: the most connections the pool opens.
    - ``socket_timeout``: seconds to wait for a read.
    - ``socket_connect_timeout``: seconds to wait for a connection.
    - ``retry_on_timeout``: whether to retry a command that timed out.
      Defaults to False.
    """

    _POOL_KEYS = frozenset(
        {
            "max_connections",
            "socket_timeout",
            "socket_connect_timeout",
            "retry_on_timeout",
        }
    )

    # A broad pattern can match a huge number of keys. Batches keep any one DEL
    # from blocking Redis and keep the full key list out of memory.
    _DELETE_BATCH_SIZE = 500

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        self.config = config

        pool_kwargs = {
            key: value for key, value in config.items() if key in self._POOL_KEYS
        }
        self.r: redis.Redis[Any] | None = redis.Redis.from_url(
            config["URI"], **pool_kwargs
        )

    @property
    def _client(self) -> "redis.Redis[Any]":
        if self.r is None:
            raise RuntimeError(f"Redis cache {self.name} connection is closed")
        return self.r

    @override
    def close(self) -> None:
        try:
            if self.r is not None:
                self.r.close()
                self.r = None
                logger.debug("Closed Redis cache connection: %s", self.name)
        except Exception:  # closing must not raise during shutdown; logged
            logger.exception("Error closing Redis cache %s", self.name)

    @property
    @override
    def capabilities(self) -> CacheCapabilities:
        return CacheCapabilities.DISTRIBUTED

    @override
    def ping(self) -> bool:
        return bool(self._client.ping())

    @override
    def get_connection(self) -> "redis.Redis[Any]":
        return self._client

    @override
    def health(self) -> CacheHealth:
        # redis-py exposes no public counters for its connection pool.
        return CacheHealth(pool=None)

    @override
    def get(self, key: str) -> CacheEntry | None:
        value = self._client.get(key)
        if value is None:
            return None
        entry: CacheEntry = json.loads(value)
        return entry

    @override
    def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
        payload = json.dumps(value)
        if ttl is None:
            self._client.set(key, payload)
            return
        # redis-py ships `py.typed` but leaves `psetex` without a return
        # annotation, so mypy --strict flags the call as untyped.
        self._client.psetex(  # type: ignore[no-untyped-call]
            key, _milliseconds(ttl), payload
        )

    @override
    def delete(self, key: str) -> None:
        self._client.delete(key)

    @override
    def keys_matching(self, pattern: str) -> list[str]:
        # `SCAN` can return the same key more than once during a full iteration
        # (rehashing, concurrent writes), so dedupe before sorting.
        #
        # The keys are `bytes` unless the `URI` sets `decode_responses`. UTF-8
        # byte order follows Unicode code-point order, so sorting the raw keys
        # and then decoding gives the memory adapter's `str` order. The `Cache`
        # service writes every key as a `str`. A key that does not decode came
        # from another client, and its `UnicodeDecodeError` propagates.
        raw_keys = sorted(set(self._client.scan_iter(match=pattern)))
        return [
            key.decode("utf-8") if isinstance(key, bytes) else key for key in raw_keys
        ]

    @override
    def count_matching(self, pattern: str) -> int:
        # `SCAN` can return the same key more than once, so dedupe to agree
        # with `keys_matching`.
        return len(set(self._client.scan_iter(match=pattern)))

    @override
    def delete_matching(self, pattern: str) -> None:
        # `scan_iter` yields `bytes`, or `str` when the `URI` sets
        # `decode_responses`. `delete()` takes either directly.
        batch: list[bytes | str] = []
        for key in self._client.scan_iter(match=pattern, count=self._DELETE_BATCH_SIZE):
            batch.append(key)
            if len(batch) >= self._DELETE_BATCH_SIZE:
                self._client.delete(*batch)
                batch.clear()
        # Redis rejects a `DEL` with zero keys, which an empty last batch
        # would send.
        if batch:
            self._client.delete(*batch)

    @override
    def clear(self) -> None:
        """Remove every key in the configured Redis database with `FLUSHDB`.

        Cache keys carry no cache-specific namespace, so this also removes any
        other data in the same database. Other databases on the server stay.
        """
        self._client.flushdb()

    @override
    def set_ttl(self, key: str, ttl: float) -> None:
        self._client.pexpire(key, _milliseconds(ttl))

    @override
    def get_ttl(self, key: str) -> float | None:
        # `PTTL` returns milliseconds. The port and the memory cache use
        # seconds, so convert.
        remaining_ms = self._client.pttl(key)

        # Redis answers `-2` for a missing key and `-1` for a key with no
        # expiry. It never answers another negative, so one comes from a broken
        # client. Raising keeps it from turning into a misleading near-zero TTL.
        if remaining_ms == -2:
            return None
        if remaining_ms == -1:
            return math.inf
        if remaining_ms < 0:
            raise ValueError(f"Unexpected PTTL value from Redis: {remaining_ms}")
        return float(remaining_ms) / 1000


_PORT_CHECK: type[CachePort] = RedisCache

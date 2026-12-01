"""The in-memory cache adapter."""

import collections.abc
import copy
import math
import time
from collections.abc import Iterator, Mapping
from fnmatch import fnmatchcase
from threading import RLock
from typing import TYPE_CHECKING, Any

from typing_extensions import override

from protean.infra.registry import caches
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


class TTLDict(collections.abc.MutableMapping[str, Any]):
    """A mapping whose entries expire after a time to live (TTL) in seconds.

    Args:
        default_ttl: Seconds an entry set with ``d[key] = value`` lives, or
            ``None`` for no expiry.
        *args: Initial entries, in any form ``dict()`` accepts.
        **kwargs: Initial entries, in any form ``dict()`` accepts.
    """

    def __init__(self, default_ttl: float | None, *args: Any, **kwargs: Any) -> None:
        self._default_ttl = default_ttl
        self._values: dict[str, tuple[float | None, Any]] = {}
        self._lock = RLock()
        self.update(*args, **kwargs)

    @override
    def __repr__(self) -> str:
        return (
            f"<TTLDict@{id(self):#08x}; ttl={self._default_ttl!r}, v={self._values!r};>"
        )

    def set_ttl(self, key: str, ttl: float, now: float | None = None) -> None:
        """Make `key` expire `ttl` seconds after `now`, or after the current time.

        Do nothing if the key is absent or has expired. The method holds one
        lock while it checks the key and writes the expiry. A concurrent delete
        cannot raise `KeyError`. An expired entry never gets a new expiry.
        """
        with self._lock:
            # Read the clock after taking the lock: a time read before a wait
            # for the lock could treat an entry that expired meanwhile as live.
            if now is None:
                now = time.time()
            if key not in self._values or self.is_expired(key, now=now, remove=True):
                return
            _expire, value = self._values[key]
            self._values[key] = (now + ttl, value)

    def get_ttl_or_none(self, key: str) -> float | None:
        """Return the seconds left before `key` expires.

        Return ``None`` when the key is absent or expired. Return `math.inf`, as
        the cache port specifies, for a key written with no TTL. The method
        holds one lock while it checks the key, evicts a stale entry and reads
        the expiry. A concurrent eviction cannot cause a `KeyError` or a stale
        reading for a key that looked live.
        """
        with self._lock:
            if key not in self._values:
                return None
            now = time.time()
            if self.is_expired(key, now=now, remove=True):
                return None
            expire, _value = self._values[key]
            if expire is None:
                return math.inf
            return expire - now

    def put(self, key: str, value: Any, ttl: float | None) -> None:
        """Store `value` under `key`, to expire `ttl` seconds from now.

        A `ttl` of `None` means the entry never expires. The value and its
        expiry are written in one step, so no reader sees the new value with
        the old expiry.
        """
        with self._lock:
            expire = None if ttl is None else time.time() + ttl
            self._values[key] = (expire, value)

    def expire_at(self, key: str, timestamp: float) -> None:
        """Make `key` expire at `timestamp`, in seconds since the epoch."""
        with self._lock:
            _expire, value = self._values[key]
            self._values[key] = (timestamp, value)

    def is_expired(
        self, key: str, now: float | None = None, remove: bool = False
    ) -> bool:
        """Return whether `key` has expired at `now`, or at the current time.

        With `remove`, delete the key when it has expired.
        """
        with self._lock:
            if now is None:
                now = time.time()
            expire, _value = self._values[key]
            if expire is None:
                return False
            expired = expire < now
            if expired and remove:
                self.__delitem__(key)
            return expired

    @override
    def __len__(self) -> int:
        with self._lock:
            for key in list(self._values.keys()):
                self.is_expired(key, remove=True)
            return len(self._values)

    @override
    def __iter__(self) -> Iterator[str]:
        with self._lock:
            for key in self._values:
                if not self.is_expired(key):
                    yield key

    @override
    def __setitem__(self, key: str, value: Any) -> None:
        with self._lock:
            expire: float | None
            if self._default_ttl is None:
                expire = None
            else:
                expire = time.time() + self._default_ttl
            self._values[key] = (expire, value)

    @override
    def __delitem__(self, key: str) -> None:
        with self._lock:
            del self._values[key]

    @override
    def __getitem__(self, key: str) -> Any:
        with self._lock:
            self.is_expired(key, remove=True)
            return self._values[key][1]


class MemoryCache(CacheTTLPort, CachePatternPort):
    """Cache adapter that keeps its entries in process memory."""

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        self.config = config

        # No default expiry: the `Cache` service passes every entry's TTL to `put`.
        self._db = TTLDict(None)

    @property
    @override
    def capabilities(self) -> CacheCapabilities:
        """Return `CacheCapabilities.LOCAL`, because each adapter holds its own entries.

        A second adapter sees none of the entries. A new adapter starts empty.
        """
        return CacheCapabilities.LOCAL

    @override
    def ping(self) -> bool:
        """Return `True`, since the memory cache has no server to reach."""
        return True

    @override
    def health(self) -> CacheHealth:
        """Return a health record with no pool, since the memory cache has none."""
        return CacheHealth(pool=None)

    @override
    def get_connection(self) -> object:
        """Return the dict that backs this cache."""
        return self._db._values

    @override
    def clear(self) -> None:
        self._db.clear()

    @override
    def get(self, key: str) -> CacheEntry | None:
        """Return a copy of the value under `key`, or `None` if absent or expired."""
        # `put` and `get` both copy the entry. A caller can change a dict it
        # passed to `put` or got from `get`. The stored entry stays as it was.
        # The Redis adapter gets the same isolation from its JSON round trip.
        value: CacheEntry | None = self._db.get(key)
        return None if value is None else copy.deepcopy(value)

    @override
    def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
        """Store a copy of `value` under `key`."""
        self._db.put(key, copy.deepcopy(value), ttl)

    @override
    def delete(self, key: str) -> None:
        self._db.pop(key, None)

    @override
    def set_ttl(self, key: str, ttl: float) -> None:
        self._db.set_ttl(key, ttl)

    @override
    def get_ttl(self, key: str) -> float | None:
        """Return the seconds left before `key` expires.

        Return `None` for a never-added key and for an unevicted expired key,
        the same as `get`. Return `math.inf` for a key with no expiry.
        """
        return self._db.get_ttl_or_none(key)

    def _matching(self, pattern: str) -> list[str]:
        # keys() is a lazy iterator that holds TTLDict's RLock for the whole
        # traversal. A list copy releases the lock before the fnmatch calls.
        key_list = list(self._db.keys())
        return [key for key in key_list if fnmatchcase(key, pattern)]

    @override
    def keys_matching(self, pattern: str) -> list[str]:
        return sorted(self._matching(pattern))

    @override
    def count_matching(self, pattern: str) -> int:
        return len(self._matching(pattern))

    @override
    def delete_matching(self, pattern: str) -> None:
        # A key can expire between the scan and this delete, so `pop` takes a
        # default.
        for key in self._matching(pattern):
            self._db.pop(key, None)


def register() -> None:
    """Register MemoryCache with Protean as the `memory` cache."""
    caches.register("memory", "protean.adapters.cache.memory.MemoryCache")


_PORT_CHECK: type[CachePort] = MemoryCache

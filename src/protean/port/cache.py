"""The ports a cache adapter implements."""

from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Flag, auto
from typing import TYPE_CHECKING, Any, Protocol

from protean.port.health import PoolStats

__all__ = [
    "CacheCapabilities",
    "CacheEntry",
    "CacheHealth",
    "CachePatternPort",
    "CachePort",
    "CacheTTLPort",
]

if TYPE_CHECKING:
    from protean.domain import Domain

CacheEntry = dict[str, Any]
"""The value stored under one key: whatever `BaseProjection.to_dict()` returns."""


class CacheCapabilities(Flag):
    """The behaviours a cache adapter supports.

    Each adapter declares one value through `CachePort.capabilities`, most
    often the tier `LOCAL` or `DISTRIBUTED`. A caller tests the flag to learn
    whether the adapter supports a behaviour.
    """

    KEY_VALUE = auto()
    """Reads, writes and deletes by key, and clearing the cache.

    Every cache adapter supports it.
    """

    TTL = auto()
    """Per-key expiry, through `CacheTTLPort`."""

    PATTERN_MATCH = auto()
    """Glob reads, counts and deletes, through `CachePatternPort`."""

    SHARED = auto()
    """A second adapter built from the same config sees the first one's writes
    while both are open."""

    DURABLE = auto()
    """Entries survive closing the adapter and building a new one from the
    same config."""

    LOCAL = KEY_VALUE | TTL | PATTERN_MATCH
    """The tier for a cache that lives inside one adapter instance."""

    DISTRIBUTED = LOCAL | SHARED | DURABLE
    """The tier for a shared cache that keeps entries after an adapter closes."""


@dataclass(frozen=True)
class CacheHealth:
    """What `CachePort.health` reports."""

    pool: PoolStats | None
    """The adapter's connection pool, or `None` for an adapter without one."""


class CachePort(Protocol):
    """The members every cache adapter implements.

    A cache adapter stores JSON-ready dicts under string keys and knows nothing
    about projections. The `Cache` service in `protean.infra.cache` builds the
    keys, serializes projections, rebuilds them and resolves TTLs before it
    calls the adapter. An adapter subclasses this protocol, or a sub-protocol,
    explicitly.
    """

    name: str
    domain: "Domain"
    config: Mapping[str, Any]

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, Any]
    ) -> None: ...

    @property
    @abstractmethod
    def capabilities(self) -> CacheCapabilities:
        """The behaviours this cache adapter supports."""

    @abstractmethod
    def ping(self) -> bool:
        """Return whether the cache is reachable."""

    @abstractmethod
    def health(self) -> CacheHealth:
        """Return the adapter's health record."""

    @abstractmethod
    def get_connection(self) -> object:
        """Return the native client, or the backing store if there is no client."""

    def close(self) -> None:
        """Release the adapter's connections. Does nothing by default."""
        # Mypy treats a Protocol member with a docstring-only body as abstract.
        # Without this return, every adapter would have to implement `close`.
        return None  # noqa: RET501

    @abstractmethod
    def clear(self) -> None:
        """Remove every entry."""

    @abstractmethod
    def get(self, key: str) -> CacheEntry | None:
        """Return the value under `key`, or `None` if the key is absent or expired."""

    @abstractmethod
    def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
        """Store `value` under `key`, replacing any earlier value and expiry.

        `ttl` is a positive, finite number of seconds, or `None` for an entry
        that never expires. A backend can refuse a TTL above its own limit,
        and the adapter then raises the backend's error. Redis refuses a TTL
        above about 9.2e15 seconds.
        """

    @abstractmethod
    def delete(self, key: str) -> None:
        """Remove `key`. Does nothing if the key is absent."""


class CacheTTLPort(CachePort, Protocol):
    """The per-key expiry members.

    An adapter that declares `CacheCapabilities.TTL` implements them.
    """

    @abstractmethod
    def set_ttl(self, key: str, ttl: float) -> None:
        """Make `key` expire `ttl` seconds from now.

        `ttl` is a positive, finite number of seconds, with the same backend
        limit as `put`. Does nothing if the key is absent or has expired.
        """

    @abstractmethod
    def get_ttl(self, key: str) -> float | None:
        """Return the seconds left before `key` expires.

        Returns `None` when the key is absent, and `math.inf` when the key
        never expires.
        """


class CachePatternPort(CachePort, Protocol):
    """The glob members of an adapter that declares `CacheCapabilities.PATTERN_MATCH`.

    A pattern is a glob. `*` matches any run of characters, `?` matches one,
    `[...]` is a character class, and other characters, including `.`, are
    literal. Bracket negation and escaping can differ between adapters, so
    callers keep patterns to the `name:::*` shape.
    """

    @abstractmethod
    def keys_matching(self, pattern: str) -> list[str]:
        """Return the distinct keys that match `pattern`, in ascending order."""

    @abstractmethod
    def count_matching(self, pattern: str) -> int:
        """Count the distinct keys that match `pattern`."""

    @abstractmethod
    def delete_matching(self, pattern: str) -> None:
        """Remove every key that matches `pattern`. Does nothing if none match."""


# Strict mypy rejects a Protocol with abstract members as a `type[CachePort]`
# value. The values are typed `type[object]` for that reason.
CAPABILITY_PORTS: dict[CacheCapabilities, type[object]] = {
    CacheCapabilities.TTL: CacheTTLPort,
    CacheCapabilities.PATTERN_MATCH: CachePatternPort,
}
"""The sub-protocol an adapter subclasses when it declares each flag."""

"""A memory cache that declares ``DURABLE`` and raises from the DURABLE test's write.

``put`` raises for any key that starts with ``durable``, and ``clear`` raises
once the adapter is closed. ``tests/conformance/test_plugin.py`` runs the cache
suite against it to show that a failed write leaves the adapter open for the
suite's teardown to clear.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from protean.adapters.cache.memory import MemoryCache
from protean.port.cache import CacheCapabilities, CacheEntry

if TYPE_CHECKING:
    from protean.domain import Domain


class FailingPutCache(MemoryCache):
    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        super().__init__(name, domain, config)
        self._closed = False

    def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
        if key.startswith("durable"):
            raise ValueError("put failed")
        super().put(key, value, ttl)

    def clear(self) -> None:
        if self._closed:
            raise RuntimeError("cleared after close")
        super().clear()

    def close(self) -> None:
        self._closed = True

    @property
    def capabilities(self) -> CacheCapabilities:
        return CacheCapabilities.LOCAL | CacheCapabilities.DURABLE

"""A memory cache that declares ``SHARED`` and ``DURABLE`` and empties on the last close.

``tests/conformance/test_plugin.py`` runs the cache suite against it to show
that the DURABLE test closes every adapter before it reads back.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from protean.adapters.cache.memory import MemoryCache, TTLDict
from protean.port.cache import CacheCapabilities

if TYPE_CHECKING:
    from protean.domain import Domain

_store = TTLDict(None)
_open_adapters = 0


class SharedVolatileCache(MemoryCache):
    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        global _open_adapters
        super().__init__(name, domain, config)
        self._db = _store
        self._closed = False
        _open_adapters += 1

    def close(self) -> None:
        global _open_adapters
        # The plugin closes the adapter, and the domain's close reaches it again.
        if self._closed:
            return
        self._closed = True
        _open_adapters -= 1
        if _open_adapters == 0:
            _store.clear()

    @property
    def capabilities(self) -> CacheCapabilities:
        return (
            CacheCapabilities.LOCAL
            | CacheCapabilities.SHARED
            | CacheCapabilities.DURABLE
        )

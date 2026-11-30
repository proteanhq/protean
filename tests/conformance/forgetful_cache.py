"""A memory cache that declares ``DURABLE`` and keeps each adapter's entries to itself.

``tests/conformance/test_plugin.py`` runs the cache suite against it to show
that the suite fails a cache whose entries do not outlast the adapter that
wrote them.
"""

from protean.adapters.cache.memory import MemoryCache
from protean.port.cache import CacheCapabilities


class ForgetfulCache(MemoryCache):
    @property
    def capabilities(self) -> CacheCapabilities:
        return CacheCapabilities.LOCAL | CacheCapabilities.DURABLE

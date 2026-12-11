"""Fixtures for the cache port's conformance suite.

The conformance plugin builds the domain with the adapter under test as its
default cache, and clears and closes that adapter after each test.
"""

import pytest

from protean.core.projection import BaseProjection
from protean.domain import Domain
from protean.fields import Identifier, String
from protean.infra.cache import Cache

# An expiry test writes with `SHORT_TTL`, reads the entry back, and sleeps for
# `PAST_SHORT_TTL`. The TTL is long enough that a slow Redis still holds the
# entry at the first read.
SHORT_TTL = 0.5
PAST_SHORT_TTL = 1.0


class CacheEntry(BaseProjection):
    """A key and its value, stored in the cache under test.

    The suite does not test value shapes that a JSON round trip changes. A `Dict`
    field with integer keys is one example. The memory cache keeps the keys as
    integers, and Redis returns them as strings.
    """

    key: Identifier(identifier=True)
    value: String(required=True)


@pytest.fixture
def cache(test_domain: Domain) -> Cache:
    """Return the `Cache` service over the adapter under test.

    `CacheEntry` is registered so `get` can rebuild its entries.
    """
    test_domain.register(CacheEntry)
    # A plain `init()` here would also tear down and rebuild every cache
    # adapter, so the `adapter` fixture some tests request would hold a
    # reference to a discarded adapter. Clearing the pending registration
    # wait is enough to let `CacheEntry` build and run.
    test_domain._release_pending()
    return test_domain.cache_for(CacheEntry)

# --8<-- [start:full]
import math

from protean import Domain, Projection
from protean.fields import Identifier, String

domain = Domain(name="CacheTTL")


class Dashboard(Projection, cache="default"):
    user_id: Identifier(identifier=True)
    summary: String()


domain.init()


def describe_ttl(cache, key):
    remaining = cache.get_ttl(key)
    if remaining is None:
        return "missing"  # no such key
    elif remaining == math.inf:
        return "never expires"
    else:
        return f"{math.ceil(remaining)}s left"  # whole seconds remaining


with domain.domain_context():
    cache = domain.cache_for(Dashboard)
    cache.add(Dashboard(user_id="u-1", summary="3 open orders"), ttl=60)

    present = describe_ttl(cache, cache.key_for(Dashboard, "u-1"))
    missing = describe_ttl(cache, cache.key_for(Dashboard, "u-2"))
# --8<-- [end:full]

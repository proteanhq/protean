# Redis Cache

The Redis cache adapter provides persistent, distributed caching with TTL support. It is the recommended cache provider for production environments.

## Overview

The Redis cache is designed for:

- **Production environments** requiring persistent cache storage
- **Multi-process deployments** where cache must be shared across workers
- **TTL-based expiry** with millisecond precision
- **Pattern-based operations** for bulk retrieval and cleanup

## Installation

```
pip install "protean[redis]"

# Or install the Redis package separately
pip install "redis>=8.0.0,<8.2.0"
```

## Configuration

```
[caches.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/2}"
TTL = 300
```

`${REDIS_URL|...}` reads the URI from the `REDIS_URL` environment variable, and uses the value after `|` when it is not set.

### Configuration Options

| Option     | Default  | Description                                 |
| ---------- | -------- | ------------------------------------------- |
| `provider` | Required | Must be `"redis"` for the Redis cache       |
| `URI`      | Required | Redis connection string                     |
| `TTL`      | `300`    | Default time-to-live in seconds. See below. |

#### What counts as a TTL

A TTL must be a positive, finite number of seconds. It may also be a string holding one, so an environment variable works:

```
[caches.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/2}"
TTL = "${CACHE_TTL|3600}"
```

Substitution runs over already-parsed TOML strings, so a TTL sourced from the environment arrives as a string; that is why the string form is accepted rather than merely tolerated.

Anything else, including `0`, a negative, `nan` or `inf`, raises a `ConfigurationError` naming the cache.

The same rule applies wherever a TTL is passed: `cache.add(projection, ttl=...)` and `cache.set_ttl(key, ttl)` take the same shapes and reject the same ones. Omitting the TTL (or passing an empty string) uses the cache's configured `TTL`.

### Connection String Format

```
redis://[[username]:[password]@]host[:port][/database]

# Examples:
redis://localhost:6379/2             # Local Redis, database 2
redis://:password@redis.prod:6379/2  # With password, database 2
```

Note

Give the cache a Redis database of its own (the `/2` suffix). `clear()` runs `FLUSHDB` on the configured database, and `RedisCache` adds no cache-specific namespace to its keys, so it removes every key in that database. If the cache shares a database with a broker, `clear()` also empties the broker's streams and consumer groups. Other databases on the server are not touched.

## Usage

Projections are automatically stored in the cache when a projector writes to a cache-backed projection. You can also interact with the cache directly. This example needs a running Redis server:

```
# fragment
import os

from protean import Domain, Projection
from protean.fields import auto

domain = Domain(name="Orders")
domain.config["caches"]["default"] = {
    "provider": "redis",
    "URI": os.environ.get("REDIS_URL", "redis://localhost:6379/2"),
    "TTL": 300,
}


class OrderSummary(Projection, cache="default"):
    order_id: str = auto(identifier=True)
    total: float | None = None


domain.init()
with domain.domain_context():
    # Get the cache that holds the projection
    cache = domain.cache_for(OrderSummary)

    # Check connectivity
    reachable = cache.ping()  # True if Redis is reachable

    # Store a projection, then ask the cache for its key
    cache.add(OrderSummary(order_id="ord-123", total=42.5))
    key = cache.key_for(OrderSummary, "ord-123")  # "order_summary:::ord-123"

    # Retrieve a cached projection
    entry = cache.get(key)

    # Count the projection's cached entries
    count = cache.count(cache.pattern_for(OrderSummary))  # "order_summary:::*"

    # Set a custom TTL on a specific key
    cache.set_ttl(key, ttl=600)  # 10 minutes
    remaining = cache.get_ttl(key)

    # Remove every key in the cache's configured database
    cache.clear()
```

`domain.cache_for(OrderSummary)` returns the `Cache` service that holds the projection, and every call above is a method of that service. The service builds the keys: `cache.key_for(OrderSummary, "ord-123")` returns the key of one entry, and `cache.pattern_for(OrderSummary)` returns the glob over all of them. `get_ttl` returns the seconds left as a float, so right after `set_ttl(..., ttl=600)` it returns a value just under or equal to `600.0`.

`RedisCache` is the adapter inside the service. It implements `CachePort`, `CacheTTLPort` and `CachePatternPort`, described in the [cache port API reference](https://docs.proteanhq.com/dev/reference/api/ports/cache/index.md).

## Limitations

- **Requires Redis Server**: Redis must be installed and running. Use `make up` to start Protean's Docker-based development services.
- **Memory Bound**: Redis stores data in memory. Ensure sufficient RAM for your cache working set.
- **No Complex Queries**: The cache API supports key-based and pattern-based lookups only. For complex queries, use a database-backed projection instead.

## Related pages

- Learn about [projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)
- Understand [cache configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md)
- Explore the [Redis broker](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/index.md) for message streaming

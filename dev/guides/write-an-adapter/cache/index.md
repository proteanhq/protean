# Write a Cache Adapter

To add a cache adapter to Protean, you implement `CachePort`, register the adapter and run the cache conformance suite against it. The worked example is `DelegatingCache`, an adapter that passes every call to the memory cache. Each member forwards its call in one statement, so you can see the shape of the adapter and replace each delegate call with a call to your store's client.

______________________________________________________________________

## What does the adapter implement?

A cache adapter implements `CachePort`, a `typing.Protocol` in `protean.port.cache`. Protean's `Cache` service, which `domain.caches[<name>]` and `domain.cache_for(<projection>)` return, builds the keys, serializes projections and resolves TTLs before it calls the adapter. The adapter stores JSON-ready dicts under string keys and knows nothing about projections.

`CachePort` has these members:

- `capabilities`, a property that returns the behaviours the adapter supports
- `get`, `put` and `delete`, which read, write and remove the value under one key
- `clear`, which removes every entry
- `ping`, which reports whether the store is reachable
- `health`, which returns a `CacheHealth` with the connection pool's stats, or `None` in its `pool` for a store without a pool
- `get_connection`, which returns the store's native client, or the backing store for an adapter without one

`close` has a default that does nothing. When the store holds connections, override `close`.

Two sub-protocols add members for optional behaviours:

- `CacheTTLPort` adds `set_ttl` and `get_ttl`, for per-key expiry.
- `CachePatternPort` adds `keys_matching`, `count_matching` and `delete_matching`, for glob patterns over keys.

The constructor takes `(name, domain, config)`, where `name` is the cache's name in the domain configuration and `config` is its `[caches.<name>]` table. The Protocol's constructor does not store them, so the adapter sets `name`, `domain` and `config` itself.

The [`CachePort` reference](https://docs.proteanhq.com/dev/api/ports/cache/index.md) lists each member's signature and what it returns or raises.

## Declare capabilities

The `capabilities` property returns a `CacheCapabilities` flag. Each flag is a behaviour, such as `TTL`: the adapter expires each key after the number of seconds it was given. An adapter that declares `TTL` subclasses `CacheTTLPort`, and one that declares `PATTERN_MATCH` subclasses `CachePatternPort`. `Domain.init()` raises `ConfigurationError` when an adapter declares either flag and does not subclass the matching protocol.

Declare only the flags the store supports. The conformance suite runs the tests a flag gates only when the adapter declares that flag, so a flag the store does not support fails those tests.

The example's `capabilities` property, in the next section, returns the memory cache's flags, `LOCAL`: `KEY_VALUE`, `TTL` and `PATTERN_MATCH`. The memory cache does not declare `SHARED` or `DURABLE`, so the conformance suite skips their tests. [Capabilities](https://docs.proteanhq.com/dev/reference/adapters/cache/#capabilities) describes the flags each built-in cache declares.

## Write the adapter

Protean's cache adapters live in `src/protean/adapters/cache/`, one module per store. The class subclasses `CachePort`, or the sub-protocols for the flags it declares, and sets `name`, `domain` and `config` in its constructor. A store with a client, such as Redis, builds it in the constructor and returns it from `get_connection()`. Each member keeps the signature the Port gives it. The example forwards every call to the memory cache:

```
from collections.abc import Mapping
from typing import Any

from protean import Domain
from protean.adapters.cache.memory import MemoryCache
from protean.infra import caches
from protean.port.cache import (
    CacheCapabilities,
    CacheEntry,
    CacheHealth,
    CachePatternPort,
    CachePort,
    CacheTTLPort,
)


class DelegatingCache(CacheTTLPort, CachePatternPort):
    """A cache that hands every operation to the memory cache.

    Replace the delegate calls with calls to your store's client.
    """

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        self.config = config
        self._delegate = MemoryCache(name, domain, config)

    @property
    def capabilities(self) -> CacheCapabilities:
        """Declare only the behaviours the store supports."""
        return self._delegate.capabilities

    # Connection and health
    def ping(self) -> bool:
        return self._delegate.ping()

    def health(self) -> CacheHealth:
        return self._delegate.health()

    def get_connection(self) -> object:
        # Return the client the constructor built
        return self._delegate.get_connection()

    def close(self) -> None:
        self._delegate.close()

    # Key-value
    def clear(self) -> None:
        self._delegate.clear()

    def get(self, key: str) -> CacheEntry | None:
        return self._delegate.get(key)

    def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
        self._delegate.put(key, value, ttl)

    def delete(self, key: str) -> None:
        self._delegate.delete(key)

    # Per-key expiry, for CacheCapabilities.TTL
    def set_ttl(self, key: str, ttl: float) -> None:
        self._delegate.set_ttl(key, ttl)

    def get_ttl(self, key: str) -> float | None:
        return self._delegate.get_ttl(key)

    # Glob patterns, for CacheCapabilities.PATTERN_MATCH
    def keys_matching(self, pattern: str) -> list[str]:
        return self._delegate.keys_matching(pattern)

    def count_matching(self, pattern: str) -> int:
        return self._delegate.count_matching(pattern)

    def delete_matching(self, pattern: str) -> None:
        self._delegate.delete_matching(pattern)
```

End the module with a typed assignment of the class to `CachePort`, as the built-in caches do. When the class leaves a member abstract, mypy reports an error on this line:

```
_PORT_CHECK: type[CachePort] = DelegatingCache
```

## Register it with an entry point

A `register()` function adds the adapter to the cache registry, `protean.infra.caches`, under the name a domain configuration uses as `provider`:

```
def register() -> None:
    """Register the cache as `provider = "delegating_memory"`."""
    caches.register("delegating_memory", f"{__name__}.DelegatingCache")
```

Protean calls `register()` through an entry point in the `protean.caches` group the first time it looks up a cache name. Add the entry-point line to the `[project.entry-points."protean.caches"]` table in Protean's `pyproject.toml`:

```
[project.entry-points."protean.caches"]
delegating_memory = "delegating_cache:register"
```

After you edit `pyproject.toml`, run `uv sync --all-extras --all-groups`. The installed package then lists the new entry point.

The example module also calls `register()` when it is imported, so a test run can load it with `-p delegating_cache`. Leave that call out of your adapter.

When the store needs an optional extra, such as a client library, put `register()` in `src/protean/adapters/cache/__init__.py`, as Redis does, and point the entry point at it. The registry stores the class's dotted path, so registering the name does not import the client library. Without the extra, looking up the name then fails on the missing module instead of reporting an unknown cache.

## Run the conformance suite

The cache conformance suite checks the adapter against the Port and against each flag it declares. Run it from a source checkout of Protean. The suite is in `tests/conformance/cache/`. The wheel that `pip install protean` fetches does not include the `tests/` folder.

```
protean test test-adapter --port cache --provider <name>
```

`<name>` is the name `register()` uses. The command prints a row for the tests that need no flag and a row for each flag the adapter declares. Each flag the adapter does not declare shows as `SKIP (not declared)`. When the store needs a connection URI or other settings, pass `--uri` or `--config`. The suite clears the cache after each test, so point it only at a cache that holds nothing else.

The command finds the adapter through its entry point, so the adapter must be installed. The example is not installed, so its test run puts the example's folder on `PYTHONPATH` and loads the module as a pytest plugin:

```
PYTHONPATH=docs_src/guides/write-an-adapter/cache \
    python -m pytest tests/conformance/cache -p delegating_cache \
    --port cache --adapter delegating_memory
```

[Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/#cli-protean-test-test-adapter) lists every option of the command.

## Configure it in `domain.toml`

A domain selects the adapter by its registered name in a `[caches.<name>]` table. Every domain that configures caches has a `default` cache:

```
[caches.default]
provider = "delegating_memory"
TTL = 120
```

Protean passes the whole table, `provider` included, to the adapter's constructor as `config`. The adapter reads its own settings from it, such as the `URI` the Redis cache reads. The `Cache` service reads `TTL` itself. On an adapter that declares `TTL`, the service passes that value to `put` when a write names no TTL, so the adapter needs no default expiry of its own. [Configuration](https://docs.proteanhq.com/dev/reference/adapters/cache/#configuration) lists the options of the built-in caches.

# CachePort

The cache Ports are the contract a cache adapter implements. Every adapter implements `CachePort`. An adapter that declares `CacheCapabilities.TTL` also subclasses `CacheTTLPort`, and one that declares `CacheCapabilities.PATTERN_MATCH` also subclasses `CachePatternPort`.

`domain.caches[<name>]` and `domain.cache_for(<projection>)` return a `Cache`. `Cache` builds the keys, serializes the projections and resolves TTLs, then calls the adapter through these Ports.

See [Cache Adapters](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md) for concrete adapter configuration, and [Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md) for a worked adapter that implements these Ports.

Bases: `Protocol`

The members every cache adapter implements.

A cache adapter stores JSON-ready dicts under string keys and knows nothing about projections. The `Cache` service in `protean.infra.cache` builds the keys, serializes projections, rebuilds them and resolves TTLs before it calls the adapter. An adapter subclasses this protocol, or a sub-protocol, explicitly.

Source code in `src/protean/port/cache.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## capabilities

```
capabilities: CacheCapabilities
```

The behaviours this cache adapter supports.

## ping

```
ping() -> bool
```

Return whether the cache is reachable.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def ping(self) -> bool:
    """Return whether the cache is reachable."""
```

## health

```
health() -> CacheHealth
```

Return the adapter's health record.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def health(self) -> CacheHealth:
    """Return the adapter's health record."""
```

## get_connection

```
get_connection() -> object
```

Return the native client, or the backing store if there is no client.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def get_connection(self) -> object:
    """Return the native client, or the backing store if there is no client."""
```

## close

```
close() -> None
```

Release the adapter's connections. Does nothing by default.

Source code in `src/protean/port/cache.py`

```
def close(self) -> None:
    """Release the adapter's connections. Does nothing by default."""
    # Mypy treats a Protocol member with a docstring-only body as abstract.
    # Without this return, every adapter would have to implement `close`.
    return None  # noqa: RET501
```

## clear

```
clear() -> None
```

Remove every entry.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def clear(self) -> None:
    """Remove every entry."""
```

## get

```
get(key: str) -> CacheEntry | None
```

Return the value under `key`, or `None` if the key is absent or expired.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def get(self, key: str) -> CacheEntry | None:
    """Return the value under `key`, or `None` if the key is absent or expired."""
```

## put

```
put(key: str, value: CacheEntry, ttl: float | None) -> None
```

Store `value` under `key`, replacing any earlier value and expiry.

`ttl` is a positive, finite number of seconds, or `None` for an entry that never expires. A backend can refuse a TTL above its own limit, and the adapter then raises the backend's error. Redis refuses a TTL above about 9.2e15 seconds.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def put(self, key: str, value: CacheEntry, ttl: float | None) -> None:
    """Store `value` under `key`, replacing any earlier value and expiry.

    `ttl` is a positive, finite number of seconds, or `None` for an entry
    that never expires. A backend can refuse a TTL above its own limit,
    and the adapter then raises the backend's error. Redis refuses a TTL
    above about 9.2e15 seconds.
    """
```

## delete

```
delete(key: str) -> None
```

Remove `key`. Does nothing if the key is absent.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def delete(self, key: str) -> None:
    """Remove `key`. Does nothing if the key is absent."""
```

## CacheTTLPort

Bases: `CachePort`, `Protocol`

The per-key expiry members.

An adapter that declares `CacheCapabilities.TTL` implements them.

Source code in `src/protean/port/cache.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## set_ttl

```
set_ttl(key: str, ttl: float) -> None
```

Make `key` expire `ttl` seconds from now.

`ttl` is a positive, finite number of seconds, with the same backend limit as `put`. Does nothing if the key is absent or has expired.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def set_ttl(self, key: str, ttl: float) -> None:
    """Make `key` expire `ttl` seconds from now.

    `ttl` is a positive, finite number of seconds, with the same backend
    limit as `put`. Does nothing if the key is absent or has expired.
    """
```

## get_ttl

```
get_ttl(key: str) -> float | None
```

Return the seconds left before `key` expires.

Returns `None` when the key is absent, and `math.inf` when the key never expires.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def get_ttl(self, key: str) -> float | None:
    """Return the seconds left before `key` expires.

    Returns `None` when the key is absent, and `math.inf` when the key
    never expires.
    """
```

## CachePatternPort

Bases: `CachePort`, `Protocol`

The glob members of an adapter that declares `CacheCapabilities.PATTERN_MATCH`.

A pattern is a glob. `*` matches any run of characters, `?` matches one, `[...]` is a character class, and other characters, including `.`, are literal. Bracket negation and escaping can differ between adapters, so callers keep patterns to the `name:::*` shape.

Source code in `src/protean/port/cache.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## keys_matching

```
keys_matching(pattern: str) -> list[str]
```

Return the distinct keys that match `pattern`, in ascending order.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def keys_matching(self, pattern: str) -> list[str]:
    """Return the distinct keys that match `pattern`, in ascending order."""
```

## count_matching

```
count_matching(pattern: str) -> int
```

Count the distinct keys that match `pattern`.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def count_matching(self, pattern: str) -> int:
    """Count the distinct keys that match `pattern`."""
```

## delete_matching

```
delete_matching(pattern: str) -> None
```

Remove every key that matches `pattern`. Does nothing if none match.

Source code in `src/protean/port/cache.py`

```
@abstractmethod
def delete_matching(self, pattern: str) -> None:
    """Remove every key that matches `pattern`. Does nothing if none match."""
```

## CacheCapabilities

Bases: `Flag`

The behaviours a cache adapter supports.

Each adapter declares one value through `CachePort.capabilities`, most often the tier `LOCAL` or `DISTRIBUTED`. A caller tests the flag to learn whether the adapter supports a behaviour.

## KEY_VALUE

```
KEY_VALUE = auto()
```

Reads, writes and deletes by key, and clearing the cache.

Every cache adapter supports it.

## TTL

```
TTL = auto()
```

Per-key expiry, through `CacheTTLPort`.

## PATTERN_MATCH

```
PATTERN_MATCH = auto()
```

Glob reads, counts and deletes, through `CachePatternPort`.

## SHARED

```
SHARED = auto()
```

A second adapter built from the same config sees the first one's writes while both are open.

## DURABLE

```
DURABLE = auto()
```

Entries survive closing the adapter and building a new one from the same config.

## LOCAL

```
LOCAL = KEY_VALUE | TTL | PATTERN_MATCH
```

The tier for a cache that lives inside one adapter instance.

## DISTRIBUTED

```
DISTRIBUTED = LOCAL | SHARED | DURABLE
```

The tier for a shared cache that keeps entries after an adapter closes.

## CacheHealth

What `CachePort.health` reports.

## pool

```
pool: PoolStats | None
```

The adapter's connection pool, or `None` for an adapter without one.

## CacheEntry

## CacheEntry

```
CacheEntry = dict[str, Any]
```

The value stored under one key: whatever `BaseProjection.to_dict()` returns.

## Cache

Service that stores projections in one cache adapter.

`domain.caches[<name>]` and `domain.cache_for(<projection>)` return one. Callers get every cache key from the service and never build one.

| RAISES               | DESCRIPTION                                                                                                                                                                                                                 |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError` | The adapter has no capabilities or config attribute, it declares TTL or PATTERN_MATCH without subclassing CacheTTLPort or CachePatternPort, or the cache config has a TTL that is not a positive, finite number of seconds. |

Source code in `src/protean/infra/cache.py`

```
def __init__(self, adapter: CachePort) -> None:
    self._adapter = adapter
    self._check_adapter_attributes()
    self._check_capability_ports()
    self._ttl = _resolve_ttl(adapter.config.get("TTL"), self._source)
    self._projections: dict[str, type[BaseProjection]] = {}
```

## name

```
name: str
```

The cache's name in the domain config.

## capabilities

```
capabilities: CacheCapabilities
```

The behaviours the adapter supports.

## key_for

```
key_for(projection_cls: type[BaseProjection], identifier: Any) -> str
```

Return the key of the entry for `identifier` of `projection_cls`.

The key is the projection class name in snake case, then `:::`, then `str(identifier)`: `key_for(OrderSummary, "ord-1")` returns `"order_summary:::ord-1"`. It needs no capability and does no I/O.

Source code in `src/protean/infra/cache.py`

```
def key_for(self, projection_cls: "type[BaseProjection]", identifier: Any) -> str:
    """Return the key of the entry for `identifier` of `projection_cls`.

    The key is the projection class name in snake case, then `:::`, then
    `str(identifier)`: `key_for(OrderSummary, "ord-1")` returns
    `"order_summary:::ord-1"`. It needs no capability and does no I/O.
    """
    return f"{_prefix_for(projection_cls)}{_KEY_SEPARATOR}{identifier!s}"
```

## pattern_for

```
pattern_for(projection_cls: type[BaseProjection]) -> str
```

Return the glob that matches every entry of `projection_cls`.

`pattern_for(OrderSummary)` returns `"order_summary:::*"`, the pattern `count` and `remove_by_key_pattern` take. It needs no capability and does no I/O.

Source code in `src/protean/infra/cache.py`

```
def pattern_for(self, projection_cls: "type[BaseProjection]") -> str:
    """Return the glob that matches every entry of `projection_cls`.

    `pattern_for(OrderSummary)` returns `"order_summary:::*"`, the pattern
    `count` and `remove_by_key_pattern` take. It needs no capability and
    does no I/O.
    """
    return f"{_prefix_for(projection_cls)}{_KEY_SEPARATOR}*"
```

## ping

```
ping() -> bool
```

Return whether the cache is reachable.

Source code in `src/protean/infra/cache.py`

```
def ping(self) -> bool:
    """Return whether the cache is reachable."""
    return self._adapter.ping()
```

## get_connection

```
get_connection() -> object
```

Return the adapter's native client, such as a `redis.Redis` instance.

Source code in `src/protean/infra/cache.py`

```
def get_connection(self) -> object:
    """Return the adapter's native client, such as a `redis.Redis` instance."""
    return self._adapter.get_connection()
```

## add

```
add(projection: BaseProjection, ttl: TTLValue | None = None) -> None
```

Cache the projection's `to_dict()` data under its key.

Each `timestamp(on="save")` field of the projection takes the domain clock's time first, so the object and the cached data both hold it.

| PARAMETER    | DESCRIPTION                                                                                                                                                                                                                                                       |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `projection` | The projection to cache. **TYPE:** `BaseProjection`                                                                                                                                                                                                               |
| `ttl`        | Seconds the entry lives, as a number or a string holding one. None or "" uses this cache's TTL, which is DEFAULT_TTL when the cache configures none. On a cache without CacheCapabilities.TTL, an unset TTL stores the entry with no expiry. **TYPE:** \`TTLValue |

| RAISES                | DESCRIPTION                                                                                          |
| --------------------- | ---------------------------------------------------------------------------------------------------- |
| `ConfigurationError`  | ttl is not a positive, finite number of seconds. The message names the cache, and nothing is cached. |
| `NotSupportedError`   | The caller supplied ttl and the cache does not support CacheCapabilities.TTL. Nothing is cached.     |
| `IncorrectUsageError` | The projection's identifier is None. Nothing is cached.                                              |

Source code in `src/protean/infra/cache.py`

```
def add(self, projection: "BaseProjection", ttl: TTLValue | None = None) -> None:
    """Cache the projection's `to_dict()` data under its key.

    Each `timestamp(on="save")` field of the projection takes the domain
    clock's time first, so the object and the cached data both hold it.

    Args:
        projection: The projection to cache.
        ttl: Seconds the entry lives, as a number or a string holding one.
            `None` or `""` uses this cache's `TTL`, which is `DEFAULT_TTL`
            when the cache configures none. On a cache without
            `CacheCapabilities.TTL`, an unset TTL stores the entry with no
            expiry.

    Raises:
        ConfigurationError: `ttl` is not a positive, finite number of
            seconds. The message names the cache, and nothing is cached.
        NotSupportedError: The caller supplied `ttl` and the cache does not
            support `CacheCapabilities.TTL`. Nothing is cached.
        IncorrectUsageError: The projection's identifier is `None`.
            Nothing is cached.
    """
    resolved_ttl = self._write_ttl(ttl)
    key = self._key_for(projection)
    refreshed = time_role_fields(type(projection), "save")
    if refreshed:
        now = _domain_now()
        for name in refreshed:
            setattr(projection, name, now)
    self._adapter.put(key, projection.to_dict(), resolved_ttl)
```

## get

```
get(key: str) -> BaseProjection | None
```

Return the projection cached under `key`, or `None` when there is none.

| RAISES     | DESCRIPTION                                               |
| ---------- | --------------------------------------------------------- |
| `KeyError` | No projection class is registered under the key's prefix. |

Source code in `src/protean/infra/cache.py`

```
def get(self, key: str) -> "BaseProjection | None":
    """Return the projection cached under `key`, or `None` when there is none.

    Raises:
        KeyError: No projection class is registered under the key's prefix.
    """
    projection_cls = self._projection_cls(key)
    value = self._adapter.get(key)
    return (
        None
        if value is None
        else build_from_dict(projection_cls, value, rebuild=True)
    )
```

## count

```
count(key_pattern: str) -> int
```

Return the number of entries whose key matches `key_pattern`.

`key_pattern` is a glob. See `_get_all` for the syntax.

| RAISES              | DESCRIPTION                                                 |
| ------------------- | ----------------------------------------------------------- |
| `NotSupportedError` | The cache does not support CacheCapabilities.PATTERN_MATCH. |

Source code in `src/protean/infra/cache.py`

```
def count(self, key_pattern: str) -> int:
    """Return the number of entries whose key matches `key_pattern`.

    `key_pattern` is a glob. See `_get_all` for the syntax.

    Raises:
        NotSupportedError: The cache does not support
            `CacheCapabilities.PATTERN_MATCH`.
    """
    return self._pattern_port().count_matching(key_pattern)
```

## remove

```
remove(projection: BaseProjection) -> None
```

Remove the projection's entry. Does nothing if there is none.

| RAISES                | DESCRIPTION                                              |
| --------------------- | -------------------------------------------------------- |
| `IncorrectUsageError` | The projection's identifier is None. Nothing is removed. |

Source code in `src/protean/infra/cache.py`

```
def remove(self, projection: "BaseProjection") -> None:
    """Remove the projection's entry. Does nothing if there is none.

    Raises:
        IncorrectUsageError: The projection's identifier is `None`.
            Nothing is removed.
    """
    self._adapter.delete(self._key_for(projection))
```

## remove_by_key

```
remove_by_key(key: str) -> None
```

Remove the entry under `key`. Does nothing if the key is absent.

Source code in `src/protean/infra/cache.py`

```
def remove_by_key(self, key: str) -> None:
    """Remove the entry under `key`. Does nothing if the key is absent."""
    self._adapter.delete(key)
```

## remove_by_key_pattern

```
remove_by_key_pattern(key_pattern: str) -> None
```

Remove every entry whose key matches `key_pattern`.

`key_pattern` is a glob. See `_get_all` for the syntax. Does nothing if the pattern matches no keys.

| RAISES              | DESCRIPTION                                                 |
| ------------------- | ----------------------------------------------------------- |
| `NotSupportedError` | The cache does not support CacheCapabilities.PATTERN_MATCH. |

Source code in `src/protean/infra/cache.py`

```
def remove_by_key_pattern(self, key_pattern: str) -> None:
    """Remove every entry whose key matches `key_pattern`.

    `key_pattern` is a glob. See `_get_all` for the syntax. Does nothing if
    the pattern matches no keys.

    Raises:
        NotSupportedError: The cache does not support
            `CacheCapabilities.PATTERN_MATCH`.
    """
    self._pattern_port().delete_matching(key_pattern)
```

## clear

```
clear() -> None
```

Remove every entry in the cache.

Source code in `src/protean/infra/cache.py`

```
def clear(self) -> None:
    """Remove every entry in the cache."""
    self._adapter.clear()
```

## set_ttl

```
set_ttl(key: str, ttl: TTLValue | None) -> None
```

Set the TTL of the entry under `key`.

Takes the same shapes as `add`: a number, or a string holding one. `None` or `""` uses this cache's `TTL`. Does nothing if the key is absent.

| RAISES               | DESCRIPTION                                                                         |
| -------------------- | ----------------------------------------------------------------------------------- |
| `NotSupportedError`  | The cache does not support CacheCapabilities.TTL.                                   |
| `ConfigurationError` | ttl is not a positive, finite number of seconds, whether or not the key is present. |

Source code in `src/protean/infra/cache.py`

```
def set_ttl(self, key: str, ttl: TTLValue | None) -> None:
    """Set the TTL of the entry under `key`.

    Takes the same shapes as `add`: a number, or a string holding one.
    `None` or `""` uses this cache's `TTL`. Does nothing if the key is
    absent.

    Raises:
        NotSupportedError: The cache does not support
            `CacheCapabilities.TTL`.
        ConfigurationError: `ttl` is not a positive, finite number of
            seconds, whether or not the key is present.
    """
    port = self._ttl_port()
    port.set_ttl(key, float(self._resolved_ttl(ttl)))
```

## get_ttl

```
get_ttl(key: str) -> float | None
```

Return the seconds remaining before `key` expires.

Returns `None` when there is no such key, and `math.inf` when the key never expires.

| RAISES              | DESCRIPTION                                       |
| ------------------- | ------------------------------------------------- |
| `NotSupportedError` | The cache does not support CacheCapabilities.TTL. |

Source code in `src/protean/infra/cache.py`

```
def get_ttl(self, key: str) -> float | None:
    """Return the seconds remaining before `key` expires.

    Returns `None` when there is no such key, and `math.inf` when the key
    never expires.

    Raises:
        NotSupportedError: The cache does not support
            `CacheCapabilities.TTL`.
    """
    return self._ttl_port().get_ttl(key)
```

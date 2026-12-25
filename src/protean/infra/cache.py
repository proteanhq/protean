"""The `Cache` service and the `Caches` container.

A cache adapter stores dicts under string keys. `Cache` wraps one adapter and
stores projections in it.
"""

import logging
import math
from collections.abc import Iterator, MutableMapping
from typing import TYPE_CHECKING, Any, cast, override

from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields.spec import time_role_fields
from protean.infra.registry import caches as cache_registry
from protean.port.cache import (
    CAPABILITY_PORTS,
    CacheCapabilities,
    CachePatternPort,
    CachePort,
    CacheTTLPort,
)
from protean.utils.from_dict import build_from_dict
from protean.utils.globals import _domain_now
from protean.utils.inflection import underscore
from protean.utils.reflection import id_field

if TYPE_CHECKING:
    from protean.core.projection import BaseProjection
    from protean.domain import Domain

logger = logging.getLogger(__name__)

DEFAULT_TTL = 300
"""Seconds a cached projection lives when the cache config sets no `TTL`."""

GET_ALL_MAX = 1000
"""The most entries `_get_all` returns before it truncates and warns.

`_get_all` reads every match into memory, so it suits tests and small stores.
Past the cap, `_get_all` returns the first `GET_ALL_MAX` entries in key order
and logs a warning naming the pattern and the match count. The warning tells
the caller to page the projection's repository instead. Callers cannot change
the cap per call.
"""

TTLValue = int | float | str
"""What a caller may pass as a TTL.

Environment substitution runs over parsed TOML strings, so a TTL read from
config arrives as a string. Every public entry point converts the value with
`_resolve_ttl`.
"""


def _reject_ttl(source: str, value: Any, reason: str) -> ConfigurationError:
    return ConfigurationError(
        f"{source} has TTL = {value!r}, which is not {reason}. Set a positive "
        "number of seconds, or an environment variable holding one: "
        'TTL = "${CACHE_TTL|3600}".'
    )


def _ttl_unset(value: Any) -> bool:
    """Return whether a caller supplied no TTL.

    `""` counts because an unset environment variable becomes `""` after
    substitution, and callers pass `os.getenv("CACHE_TTL", "")`. `0` counts as
    a supplied TTL, which `_resolve_ttl` rejects.
    """
    return value is None or value == ""


def _resolve_ttl(value: Any, source: str) -> int | float:
    """Normalise a `TTL` to a positive, finite number of seconds.

    `value` may be a number or a string holding one. `None` or `""` returns
    `DEFAULT_TTL`.

    Raises:
        ConfigurationError: `value` is a boolean, not a number, NaN, infinite,
            zero or negative. The message names `source`.
    """
    if value is None or value == "":
        return DEFAULT_TTL
    # `bool` is a subclass of `int`. `TTL = true` in config is a typo, so it
    # is rejected instead of read as one second.
    if isinstance(value, bool):
        raise _reject_ttl(source, value, "a number of seconds")

    if isinstance(value, (int, float)):
        number: int | float = value
    else:
        try:
            text = str(value).strip()
            number = int(text) if text.lstrip("+-").isdigit() else float(text)
        except (TypeError, ValueError):
            raise _reject_ttl(source, value, "a number of seconds") from None

    # Every comparison with NaN is false, so a NaN TTL would make the memory
    # cache keep entries forever without an error. `math.isfinite` raises
    # `OverflowError` for an int too large to convert to a float.
    try:
        finite = math.isfinite(number)
    except OverflowError:
        finite = False
    if not finite:
        raise _reject_ttl(source, value, "a finite number of seconds")
    if number <= 0:
        raise _reject_ttl(source, value, "a positive number of seconds")
    return number


def _missing_port_members(adapter_cls: type, port: type[object]) -> list[str]:
    added = sorted(
        getattr(port, "__abstractmethods__", frozenset())
        - CachePort.__abstractmethods__
    )
    return [member for member in added if not hasattr(adapter_cls, member)]


_REQUIRED_ADAPTER_ATTRIBUTES = ("capabilities", "config")

_KEY_SEPARATOR = ":::"


def _prefix_for(projection_cls: "type[BaseProjection]") -> str:
    return underscore(projection_cls.__name__)


class Cache:
    """Service that stores projections in one cache adapter.

    `domain.caches[<name>]` and `domain.cache_for(<projection>)` return one.
    Callers get every cache key from the service and never build one.

    Raises:
        ConfigurationError: The adapter has no `capabilities` or `config`
            attribute, it declares `TTL` or `PATTERN_MATCH` without subclassing
            `CacheTTLPort` or `CachePatternPort`, or the cache config has a
            `TTL` that is not a positive, finite number of seconds.
    """

    def __init__(self, adapter: CachePort) -> None:
        self._adapter = adapter
        self._check_adapter_attributes()
        self._check_capability_ports()
        self._ttl = _resolve_ttl(adapter.config.get("TTL"), self._source)
        self._projections: dict[str, type[BaseProjection]] = {}

    @property
    def name(self) -> str:
        """The cache's name in the domain config."""
        return self._adapter.name

    @property
    def capabilities(self) -> CacheCapabilities:
        """The behaviours the adapter supports."""
        return self._adapter.capabilities

    @property
    def _source(self) -> str:
        return f"Cache '{self._adapter.name}'"

    def _check_adapter_attributes(self) -> None:
        # An adapter written for the earlier cache base class has neither
        # attribute, and would otherwise fail later with a bare `AttributeError`.
        adapter_cls = type(self._adapter)
        for attribute in _REQUIRED_ADAPTER_ATTRIBUTES:
            if not hasattr(self._adapter, attribute):
                raise ConfigurationError(
                    f"{self._source} uses {adapter_cls.__name__}, which has no "
                    f"`{attribute}` attribute. A cache adapter implements "
                    "`protean.port.cache.CachePort`."
                )

    def _check_capability_ports(self) -> None:
        adapter_cls = type(self._adapter)
        for flag, port in CAPABILITY_PORTS.items():
            if flag in self._adapter.capabilities and port not in adapter_cls.__mro__:
                message = (
                    f"{self._source} declares CacheCapabilities.{flag.name}, but "
                    f"{adapter_cls.__name__} does not subclass {port.__name__}."
                )
                missing = _missing_port_members(adapter_cls, port)
                if missing:
                    message += f" It does not implement: {', '.join(missing)}."
                raise ConfigurationError(message)

    def _require(self, flag: CacheCapabilities) -> None:
        if flag not in self._adapter.capabilities:
            raise NotSupportedError(
                f"{self._source} does not support CacheCapabilities.{flag.name}."
            )

    def _ttl_port(self) -> CacheTTLPort:
        self._require(CacheCapabilities.TTL)
        return cast(CacheTTLPort, self._adapter)

    def _pattern_port(self) -> CachePatternPort:
        self._require(CacheCapabilities.PATTERN_MATCH)
        return cast(CachePatternPort, self._adapter)

    def key_for(self, projection_cls: "type[BaseProjection]", identifier: Any) -> str:
        """Return the key of the entry for `identifier` of `projection_cls`.

        The key is the projection class name in snake case, then `:::`, then
        `str(identifier)`: `key_for(OrderSummary, "ord-1")` returns
        `"order_summary:::ord-1"`. It needs no capability and does no I/O.
        """
        return f"{_prefix_for(projection_cls)}{_KEY_SEPARATOR}{identifier!s}"

    def pattern_for(self, projection_cls: "type[BaseProjection]") -> str:
        """Return the glob that matches every entry of `projection_cls`.

        `pattern_for(OrderSummary)` returns `"order_summary:::*"`, the pattern
        `count` and `remove_by_key_pattern` take. It needs no capability and
        does no I/O.
        """
        return f"{_prefix_for(projection_cls)}{_KEY_SEPARATOR}*"

    def _key_for(self, projection: "BaseProjection") -> str:
        id_f = id_field(projection)
        assert id_f is not None
        assert id_f.field_name is not None
        identifier = getattr(projection, id_f.field_name)
        if identifier is None:
            raise IncorrectUsageError(
                f"Projection `{type(projection).__name__}` has no value for its "
                f"identifier `{id_f.field_name}`, so it has no cache key."
            )
        return self.key_for(type(projection), identifier)

    def _projection_cls(self, key: str) -> "type[BaseProjection]":
        prefix = key.split(_KEY_SEPARATOR)[0]
        if prefix not in self._projections:
            raise KeyError(
                f"No projection is registered in {self._source} under {prefix!r}. "
                "Build keys with `key_for` and patterns with `pattern_for`."
            )
        return self._projections[prefix]

    def _write_ttl(self, ttl: TTLValue | None) -> float | None:
        """Return the TTL for `put`, or `None` for no expiry.

        A TTL the caller supplied is resolved first, so a bad value raises
        `ConfigurationError` before `NotSupportedError` on a cache without
        `TTL`. An unset TTL falls back to the cache's configured `TTL`, which
        applies only when the adapter declares `TTL`.
        """
        if _ttl_unset(ttl):
            if CacheCapabilities.TTL in self._adapter.capabilities:
                return float(self._ttl)
            return None
        resolved = self._resolved_ttl(ttl)
        self._require(CacheCapabilities.TTL)
        return float(resolved)

    def _resolved_ttl(self, ttl: TTLValue | None) -> int | float:
        """Return the caller's TTL resolved, or this cache's `TTL` when it is unset.

        On a cache configured for an hour, `add(p, ttl=os.getenv("CACHE_TTL", ""))`
        stores the entry for an hour.
        """
        if _ttl_unset(ttl):
            return self._ttl
        return _resolve_ttl(ttl, self._source)

    def _capped(self, keys: list[str], key_pattern: str) -> list[str]:
        if len(keys) > GET_ALL_MAX:
            logger.warning(
                "cache _get_all(%r) matched %d entries; returning the first %d "
                "in key order. _get_all is a bounded utility, not a paged read: "
                "page large projection sets through the projection's repository.",
                key_pattern,
                len(keys),
                GET_ALL_MAX,
            )
            return keys[:GET_ALL_MAX]
        return keys

    def _register_projection(self, projection_cls: "type[BaseProjection]") -> None:
        """Register a projection class so `get` can rebuild its entries."""
        self._projections[_prefix_for(projection_cls)] = projection_cls

    def _close(self) -> None:
        self._adapter.close()

    def ping(self) -> bool:
        """Return whether the cache is reachable."""
        return self._adapter.ping()

    def get_connection(self) -> object:
        """Return the adapter's native client, such as a `redis.Redis` instance."""
        return self._adapter.get_connection()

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

    def _get_all(self, key_pattern: str) -> "list[BaseProjection]":
        """Return the projections matching `key_pattern`, in ascending key order.

        It reads every matching entry and may scan the whole keyspace. Use it
        for tests and small stores. To page a large projection set, query the
        projection's repository (`repository_for(Projection).query`).

        `key_pattern` is a glob. `*` matches any run of characters, `?`
        matches one, `[...]` is a character class, and other characters,
        including `.`, are literal. Bracket negation and escaping can differ
        between adapters, so pass the pattern `pattern_for` returns.

        It returns at most `GET_ALL_MAX` entries. Past that it returns the
        first `GET_ALL_MAX` in key order and logs a warning.

        Raises:
            NotSupportedError: The cache does not support
                `CacheCapabilities.PATTERN_MATCH`.
            KeyError: The text before `:::` in `key_pattern` is not a
                registered projection name. A pattern that starts with a glob,
                such as `"*"`, raises this too.
        """
        port = self._pattern_port()
        projection_cls = self._projection_cls(key_pattern)
        keys = self._capped(port.keys_matching(key_pattern), key_pattern)
        # A key can expire between the scan and this read, so skip a `None`.
        return [
            build_from_dict(projection_cls, value, rebuild=True)
            for key in keys
            if (value := port.get(key)) is not None
        ]

    def count(self, key_pattern: str) -> int:
        """Return the number of entries whose key matches `key_pattern`.

        `key_pattern` is a glob. See `_get_all` for the syntax.

        Raises:
            NotSupportedError: The cache does not support
                `CacheCapabilities.PATTERN_MATCH`.
        """
        return self._pattern_port().count_matching(key_pattern)

    def remove(self, projection: "BaseProjection") -> None:
        """Remove the projection's entry. Does nothing if there is none.

        Raises:
            IncorrectUsageError: The projection's identifier is `None`.
                Nothing is removed.
        """
        self._adapter.delete(self._key_for(projection))

    def remove_by_key(self, key: str) -> None:
        """Remove the entry under `key`. Does nothing if the key is absent."""
        self._adapter.delete(key)

    def remove_by_key_pattern(self, key_pattern: str) -> None:
        """Remove every entry whose key matches `key_pattern`.

        `key_pattern` is a glob. See `_get_all` for the syntax. Does nothing if
        the pattern matches no keys.

        Raises:
            NotSupportedError: The cache does not support
                `CacheCapabilities.PATTERN_MATCH`.
        """
        self._pattern_port().delete_matching(key_pattern)

    def clear(self) -> None:
        """Remove every entry in the cache."""
        self._adapter.clear()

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

    def get_ttl(self, key: str) -> float | None:
        """Return the seconds remaining before `key` expires.

        Returns `None` when there is no such key, and `math.inf` when the key
        never expires.

        Raises:
            NotSupportedError: The cache does not support
                `CacheCapabilities.TTL`.
        """
        return self._ttl_port().get_ttl(key)


def _close_quietly(name: str, adapter: CachePort) -> None:
    try:
        adapter.close()
    # Cleanup on the way to re-raising an error: a failure here is logged and
    # must not replace that error. An adapter written for the earlier cache
    # base class may have no `close`, which lands here too.
    except Exception:
        logger.exception("Error closing cache '%s'", name)


class Caches(MutableMapping[str, Cache]):
    """The domain's caches, by name, each a `Cache` around its adapter."""

    def __init__(self, domain: "Domain") -> None:
        self.domain = domain
        self._caches: dict[str, Cache] | None = None

    @override
    def __getitem__(self, key: str) -> Cache:
        if not self._caches:
            raise KeyError(key)
        return self._caches[key]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self._caches) if self._caches else iter({})

    @override
    def __len__(self) -> int:
        return len(self._caches) if self._caches else 0

    @override
    def __setitem__(self, key: str, value: Cache) -> None:
        if self._caches is None:
            self._caches = {}

        self._caches[key] = value

    @override
    def __delitem__(self, key: str) -> None:
        if not self._caches:
            raise KeyError(key)
        del self._caches[key]

    def close(self) -> None:
        """Close every cache's adapter. Logs a failure and closes the other caches."""
        if self._caches:
            for name, cache in self._caches.items():
                try:
                    cache._close()
                except Exception:
                    logger.exception("Error closing cache '%s'", name)
            logger.debug("All caches closed")

    def _initialize(self) -> None:
        """Build a `Cache` for each cache in the domain config.

        Raises:
            ConfigurationError: The config has caches and no `default` cache,
                names a provider class the registry cannot load, or holds a
                cache that fails the `Cache` checks. On this or any other
                error, every adapter built so far is closed first.
        """
        # A second `domain.init()` call would otherwise leak the open
        # connections. The closed caches are dropped, so a refused init leaves
        # none behind.
        self.close()
        self._caches = None

        configured_caches = self.domain.config["caches"]
        cache_objects: dict[str, Cache] = {}

        if configured_caches and isinstance(configured_caches, dict):
            if "default" not in configured_caches:
                raise ConfigurationError("You must define a 'default' provider")

            for cache_name, config in configured_caches.items():
                try:
                    cache_objects[cache_name] = self._build_cache(cache_name, config)
                except Exception:
                    # The caches built before the failure never reach
                    # `self._caches`, so `close()` would not see them.
                    for built_name, built in cache_objects.items():
                        _close_quietly(built_name, built._adapter)
                    raise

        self._caches = cache_objects

    def _build_cache(self, cache_name: str, config: dict[str, Any]) -> Cache:
        """Build the `Cache` for one configured cache.

        Raises:
            ConfigurationError: The registry cannot load the provider class, or
                the adapter fails the `Cache` checks. On this or any other
                error after the adapter is built, the adapter is closed first.
        """
        cache_cls = cache_registry.get(config["provider"])
        adapter = cache_cls(cache_name, self.domain, config)
        try:
            return Cache(adapter)
        except Exception:
            _close_quietly(cache_name, adapter)
            raise

    def get_connection(self, provider_name: str = "default") -> object:
        """Return the native client of the cache named `provider_name`.

        Raises:
            ConfigurationError: No cache is configured with that name.
        """
        if self._caches is None:
            self._initialize()

        assert self._caches is not None

        if provider_name not in self._caches:
            configured = sorted(str(name) for name in self._caches)
            raise ConfigurationError(
                f"No cache configured with name '{provider_name}'. "
                f"Configured caches: {', '.join(configured) or 'none'}"
            )
        return self._caches[provider_name].get_connection()

    def cache_for(self, projection_cls: "type[BaseProjection]") -> Cache:
        """Return the cache of `projection_cls` and register the projection with it."""
        if self._caches is None:
            self._initialize()

        # A cache-backed projection names its cache in `meta_.cache`. For backward
        # compatibility, `cache_for()` falls back to `meta_.database` for a
        # projection without that registration.
        cache_name = projection_cls.meta_.cache or projection_cls.meta_.database

        cache = self[cache_name]

        if _prefix_for(projection_cls) not in cache._projections:
            cache._register_projection(projection_cls)

        return cache

"""A cache TTL that arrives as a string must still be a number of seconds.

The `protean new` scaffold ships `TTL = "${CACHE_TTL|3600}"`. Protean
substitutes environment variables into TOML strings after it parses the file.
The value reaches the adapter as `"3600"`. Protean does not convert it back.
Without coercion, the Redis adapter computes `"3600" * 1000`, a 4000-digit
expiry. The memory adapter raises `TypeError` on the first write. Both errors
are raised far from the config that caused them, so the `Cache` service coerces
the TTL.
"""

from __future__ import annotations

import pytest

from protean.adapters.cache.memory import MemoryCache
from protean.adapters.cache.redis import _milliseconds
from protean.exceptions import ConfigurationError
from protean.infra.cache import DEFAULT_TTL, Cache, _resolve_ttl


class TestTTLCoercion:
    @pytest.mark.parametrize(
        ("configured", "expected"),
        [
            ("3600", 3600),
            (" 3600 ", 3600),
            ("+3600", 3600),
            ("2.5", 2.5),
            (3600, 3600),
            (2.5, 2.5),
        ],
    )
    def test_a_numeric_value_resolves_to_a_number(self, configured, expected):
        resolved = _resolve_ttl(configured, "default")
        assert resolved == expected
        assert isinstance(resolved, (int, float))
        assert not isinstance(resolved, str)

    def test_an_integral_string_stays_an_int(self):
        """A float such as `3600.0` seconds would read oddly in a log line."""
        assert isinstance(_resolve_ttl("3600", "default"), int)

    @pytest.mark.parametrize("configured", [None, ""])
    def test_an_unset_ttl_falls_back_to_the_default(self, configured):
        assert _resolve_ttl(configured, "default") == DEFAULT_TTL


class TestTTLIsRejectedWhenItIsNotSeconds:
    """A wrong TTL should name the cache, not surface later as a `TypeError`."""

    def test_a_non_numeric_string_is_rejected(self):
        with pytest.raises(ConfigurationError) as exc:
            _resolve_ttl("one hour", "sessions")
        assert "sessions" in str(exc.value)
        assert "CACHE_TTL" in str(exc.value)

    def test_an_unresolved_env_var_is_rejected(self):
        """A typo in the variable name leaves this unresolved string."""
        with pytest.raises(ConfigurationError):
            _resolve_ttl("${CACHE_TTL}", "default")

    def test_a_boolean_is_rejected_rather_than_read_as_one_second(self):
        with pytest.raises(ConfigurationError) as exc:
            _resolve_ttl(True, "default")
        assert "number of seconds" in str(exc.value)


def _cache(name, config):
    return Cache(MemoryCache(name, None, config))


class TestTheAdaptersUseTheResolvedValue:
    def test_memory_cache_accepts_a_string_ttl(self):
        cache = _cache("default", {"provider": "memory", "TTL": "3600"})
        assert cache._resolved_ttl(None) == 3600
        cache._adapter.put("k", {"a": 1}, cache._write_ttl(None))
        assert cache._adapter.get("k") == {"a": 1}
        assert 3590 <= cache._adapter.get_ttl("k") <= 3600

    def test_memory_cache_without_a_ttl_still_works(self):
        cache = _cache("default", {"provider": "memory"})
        assert cache._resolved_ttl(None) == DEFAULT_TTL

    def test_the_redis_expiry_is_computable_from_a_string_ttl(self):
        """`_milliseconds(ttl)` is what `psetex` receives."""
        resolved = _resolve_ttl("3600", "default")
        assert _milliseconds(resolved) == 3_600_000


class TestTTLMustBePositiveAndFinite:
    """`float()` parses NaN and infinity. `_resolve_ttl` rejects both.

    `float("nan")` succeeds. Each `<` or `>` comparison against NaN is false. The
    memory cache would then hold an entry with a NaN TTL forever, with nothing
    raised and nothing logged. NaN and infinity fail at the Redis write (`ValueError`,
    `OverflowError`), but far from the config that caused them. A negative TTL
    reaches Redis as a negative expiry.
    """

    @pytest.mark.parametrize("configured", ["nan", "NaN", float("nan")])
    def test_nan_is_rejected(self, configured):
        with pytest.raises(ConfigurationError, match="finite"):
            _resolve_ttl(configured, "Cache 'default'")

    @pytest.mark.parametrize(
        "configured", ["inf", "-inf", "Infinity", float("inf"), float("-inf")]
    )
    def test_infinity_is_rejected(self, configured):
        with pytest.raises(ConfigurationError, match="finite"):
            _resolve_ttl(configured, "Cache 'default'")

    @pytest.mark.parametrize(
        "configured",
        [pytest.param(10**400, id="int"), pytest.param("1" + "0" * 400, id="str")],
    )
    def test_an_int_too_large_for_a_float_is_rejected(self, configured):
        with pytest.raises(ConfigurationError, match="finite"):
            _resolve_ttl(configured, "Cache 'default'")

    @pytest.mark.parametrize("configured", ["-5", -5, "0", 0, -0.5])
    def test_zero_and_negative_are_rejected(self, configured):
        with pytest.raises(ConfigurationError, match="positive"):
            _resolve_ttl(configured, "Cache 'default'")

    def test_the_message_names_the_cache(self):
        with pytest.raises(ConfigurationError) as exc:
            _resolve_ttl("nan", "Cache 'sessions'")
        assert "sessions" in str(exc.value)

    def test_a_nan_ttl_no_longer_reaches_the_memory_cache(self):
        with pytest.raises(ConfigurationError):
            _cache("default", {"provider": "memory", "TTL": "nan"})


class TestAPerCallTTL:
    def test_an_explicit_ttl_is_used(self):
        cache = _cache("default", {"provider": "memory", "TTL": 300})
        assert cache._resolved_ttl(60) == 60

    def test_omitting_it_falls_back_to_the_cache_default(self):
        cache = _cache("default", {"provider": "memory", "TTL": 900})
        assert cache._resolved_ttl(None) == 900

    def test_a_string_per_call_ttl_is_coerced_like_config(self):
        cache = _cache("default", {"provider": "memory"})
        assert cache._resolved_ttl("60") == 60

    def test_zero_is_rejected_rather_than_silently_becoming_the_default(self):
        cache = _cache("default", {"provider": "memory", "TTL": 300})
        with pytest.raises(ConfigurationError, match="positive"):
            cache._resolved_ttl(0)

    def test_an_empty_string_falls_back_to_the_cache_not_the_global_default(self):
        """`ttl=os.getenv("CACHE_TTL", "")` must not shorten a configured TTL.

        `_resolve_ttl("")` returns `DEFAULT_TTL`. That default fits when a cache
        is built and has no other TTL. On a per-call
        path the cache already has a TTL. Deferring to `_resolve_ttl` there
        would cache for five minutes on a cache configured for an hour.
        """
        cache = _cache("sessions", {"provider": "memory", "TTL": 3600})

        assert cache._resolved_ttl("") == 3600
        assert cache._resolved_ttl(None) == 3600

    def test_an_empty_string_still_reaches_the_global_default_when_unconfigured(self):
        cache = _cache("plain", {"provider": "memory"})

        assert cache._resolved_ttl("") == DEFAULT_TTL

    def test_a_string_zero_is_still_rejected(self):
        cache = _cache("sessions", {"provider": "memory", "TTL": 3600})
        with pytest.raises(ConfigurationError, match="positive"):
            cache._resolved_ttl("0")

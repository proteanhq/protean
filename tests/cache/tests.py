import time

import pytest

from protean import Domain
from protean.adapters.cache.memory import MemoryCache, TTLDict
from protean.core.projection import BaseProjection
from protean.fields import Identifier, String
from protean.infra.cache import DEFAULT_TTL


class Token(BaseProjection):
    key: Identifier(identifier=True)
    user_id: Identifier(required=True)
    email: String(required=True)


class TestMemoryCacheHealth:
    def test_health_reports_no_pool_counters(self, test_domain):
        assert test_domain.caches["default"]._adapter.health().pool is None


class TestAddWithAnExplicitTTL:
    @pytest.fixture(autouse=True)
    def _register_token(self, test_domain):
        test_domain.register(Token)

    def _token(self):
        return Token(key="tok-1", user_id="u-1", email="a@example.com")

    def test_an_explicit_ttl_is_applied_to_the_key(self, test_domain):
        cache = test_domain.cache_for(Token)
        cache.add(self._token(), ttl=45)

        assert cache.get_ttl("token:::tok-1") == pytest.approx(45, abs=1)

    def test_a_string_ttl_is_coerced(self, test_domain):
        """A caller reading a TTL out of config gets a string, same as `TTL=`."""
        cache = test_domain.cache_for(Token)
        cache.add(self._token(), ttl="45")

        assert cache.get_ttl("token:::tok-1") == pytest.approx(45, abs=1)

    def test_omitting_the_ttl_uses_the_cache_default(self, test_domain):
        cache = test_domain.cache_for(Token)
        cache.add(self._token())

        assert cache.get_ttl("token:::tok-1") == pytest.approx(DEFAULT_TTL, abs=1)

    def test_a_zero_ttl_is_rejected_not_silently_replaced(self, test_domain):
        from protean.exceptions import ConfigurationError

        cache = test_domain.cache_for(Token)
        with pytest.raises(ConfigurationError, match="positive"):
            cache.add(self._token(), ttl=0)


class TestSetTTLTakesTheSameShapesAsAdd:
    @pytest.fixture(autouse=True)
    def _register_token(self, test_domain):
        test_domain.register(Token)

    def _stored(self, test_domain):
        cache = test_domain.cache_for(Token)
        cache.add(Token(key="tok-2", user_id="u-1", email="a@example.com"))
        return cache, "token:::tok-2"

    def test_a_numeric_ttl_works(self, test_domain):
        cache, key = self._stored(test_domain)
        cache.set_ttl(key, 45)
        assert cache.get_ttl(key) == pytest.approx(45, abs=1)

    def test_a_string_ttl_works_too(self, test_domain):
        cache, key = self._stored(test_domain)
        cache.set_ttl(key, "45")
        assert cache.get_ttl(key) == pytest.approx(45, abs=1)

    @pytest.mark.parametrize("unset", [None, ""])
    def test_an_unset_ttl_uses_the_cache_ttl(self, test_domain, unset):
        cache, key = self._stored(test_domain)
        cache.set_ttl(key, 45)
        cache.set_ttl(key, unset)
        assert cache.get_ttl(key) == pytest.approx(300, abs=1)

    @pytest.mark.parametrize("bad", [0, -5, "nan", "inf", "later"])
    def test_a_bad_ttl_is_rejected_the_same_way_as_in_add(self, test_domain, bad):
        from protean.exceptions import ConfigurationError

        cache, key = self._stored(test_domain)
        with pytest.raises(ConfigurationError):
            cache.set_ttl(key, bad)


class TestAFailedAddLeavesNothingBehind:
    @pytest.fixture(autouse=True)
    def _register_token(self, test_domain):
        test_domain.register(Token)

    def test_a_rejected_ttl_caches_nothing(self, test_domain):
        from protean.exceptions import ConfigurationError

        cache = test_domain.cache_for(Token)
        token = Token(key="tok-3", user_id="u-1", email="a@example.com")

        with pytest.raises(ConfigurationError):
            cache.add(token, ttl="nan")

        assert cache.get("token:::tok-3") is None

    @pytest.mark.parametrize("bad", [0, -1, "inf", "soon"])
    def test_nothing_is_cached_for_any_rejected_shape(self, test_domain, bad):
        from protean.exceptions import ConfigurationError

        cache = test_domain.cache_for(Token)
        token = Token(key="tok-4", user_id="u-1", email="a@example.com")

        with pytest.raises(ConfigurationError):
            cache.add(token, ttl=bad)

        assert cache.get("token:::tok-4") is None

    def test_an_empty_ttl_behaves_exactly_like_omitting_it(self, test_domain):
        """Otherwise `ttl=""` restarts the expiry the insert had just set."""
        cache = test_domain.cache_for(Token)
        cache.add(Token(key="e1", user_id="u", email="a@b.com"), ttl="")
        cache.add(Token(key="e2", user_id="u", email="a@b.com"))

        assert cache.get_ttl("token:::e1") == pytest.approx(
            cache.get_ttl("token:::e2"), abs=1
        )


class TestTTLDictGetTTLOrNone:
    """The atomic read `MemoryCache.get_ttl` delegates to."""

    def test_evicts_and_returns_none_for_an_expired_but_present_entry(self):
        """`get_ttl_or_none` evicts an expired entry in the same locked read.

        `MemoryCache.get_ttl` therefore never returns a stale negative TTL. The
        test back-dates the expiry instead of sleeping.
        """
        from protean.adapters.cache.memory import TTLDict

        ttl_dict = TTLDict(default_ttl=300)
        ttl_dict["k"] = "v"
        ttl_dict.expire_at("k", 0.0)
        assert "k" in ttl_dict._values

        assert ttl_dict.get_ttl_or_none("k") is None
        assert "k" not in ttl_dict._values

    def test_returns_seconds_for_a_live_entry(self):
        from protean.adapters.cache.memory import TTLDict

        ttl_dict = TTLDict(default_ttl=300)
        ttl_dict["k"] = "v"
        assert ttl_dict.get_ttl_or_none("k") == pytest.approx(300, abs=1)

    def test_returns_none_for_a_missing_key(self):
        from protean.adapters.cache.memory import TTLDict

        assert TTLDict(default_ttl=300).get_ttl_or_none("nope") is None

    def test_returns_math_inf_for_a_never_expiring_entry(self):
        """The helper follows the port's shared no-expiry contract instead of raising.

        `MemoryCache` itself never writes an entry with no expiry.
        """
        from protean.adapters.cache.memory import TTLDict

        ttl_dict = TTLDict(default_ttl=None)
        ttl_dict["k"] = "v"
        assert ttl_dict.get_ttl_or_none("k") == float("inf")


@pytest.mark.no_test_domain
class TestCachesMapping:
    """`domain.caches` reads and writes like a mapping of cache name to cache."""

    def test_a_cache_set_before_init_can_be_read_back(self):
        domain = Domain(name="Test")
        cache = MemoryCache("extra", domain, {})

        domain.caches["extra"] = cache

        assert domain.caches["extra"] is cache
        assert len(domain.caches) == 1
        assert "extra" in domain.caches
        assert list(domain.caches) == ["extra"]

    def test_reading_a_missing_cache_before_init_raises_key_error(self):
        domain = Domain(name="Test")

        with pytest.raises(KeyError):
            domain.caches["extra"]

    def test_deleting_before_init_raises_key_error(self):
        """Deleting a name before init raises KeyError naming it (#2019)."""
        domain = Domain(name="Test")

        with pytest.raises(KeyError, match="default"):
            del domain.caches["default"]

    def test_deleting_a_cache_after_init_removes_it(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        del domain.caches["default"]

        assert "default" not in domain.caches
        assert len(domain.caches) == 0

    def test_deleting_a_missing_cache_after_init_raises_key_error(self):
        """Deleting an unconfigured name raises KeyError and keeps the rest (#2019)."""
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with pytest.raises(KeyError, match="missing"):
            del domain.caches["missing"]

        assert list(domain.caches) == ["default"]


class TestTTLDictSetTTL:
    def test_an_expired_key_is_not_revived(self):
        store = TTLDict(None)
        store.put("k", {"a": 1}, 1)

        store.set_ttl("k", 60, now=time.time() + 5)

        assert store.get_ttl_or_none("k") is None
        assert "k" not in store._values

    def test_an_absent_key_is_not_created(self):
        store = TTLDict(None)

        store.set_ttl("absent", 60)

        assert store._values == {}

    def test_an_entry_that_expires_while_set_ttl_waits_for_the_lock_stays_expired(
        self, monkeypatch
    ):
        """`set_ttl` reads the clock after it takes the lock."""
        import threading

        from protean.adapters.cache import memory

        clock = [100.0]
        monkeypatch.setattr(memory.time, "time", lambda: clock[0])

        ttl_dict = TTLDict(default_ttl=300)
        ttl_dict.put("k", "v", ttl=10)  # expires at 110

        ttl_dict._lock.acquire()
        worker = threading.Thread(target=ttl_dict.set_ttl, args=("k", 60))
        worker.start()
        worker.join(timeout=0.2)  # the worker is now blocked on the lock
        clock[0] = 200.0  # the entry expires while the worker waits
        ttl_dict._lock.release()
        worker.join()

        assert "k" not in ttl_dict._values

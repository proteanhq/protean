"""A cache-backed projection needs an identifier that is set before it is cached.

A cache never assigns an identifier, and entries with a `None` identifier would
share one key.
"""

import pytest

from protean import Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field


class CachedLogWithGeneratedIdentifier(Projection, cache="default"):
    entry: str = auto(identifier=True)
    message: str | None = None


class Contact(Projection, cache="default"):
    cid: str = auto(identifier=True)
    name: str | None = None


class Counter(Projection, cache="default"):
    cid: int = field(identifier=True)
    name: str | None = None


class TestRegistration:
    def test_generated_identifier_with_cache_registers(self, test_domain):
        test_domain.register(CachedLogWithGeneratedIdentifier)

        assert CachedLogWithGeneratedIdentifier.meta_.cache == "default"


class TestCacheRejectsAMissingIdentifier:
    def test_add_raises_and_writes_nothing(self, test_domain):
        test_domain.register(Contact)

        test_domain.init(traverse=False)
        cache = test_domain.cache_for(Contact)
        contact = Contact(cid="1", name="Ada")
        object.__setattr__(contact, "cid", None)

        with pytest.raises(IncorrectUsageError) as exc:
            cache.add(contact)

        assert "`Contact`" in str(exc.value)
        assert "`cid`" in str(exc.value)
        assert list(cache.get_connection()) == []

    def test_remove_raises_and_deletes_nothing(self, test_domain):
        test_domain.register(Contact)

        test_domain.init(traverse=False)
        cache = test_domain.cache_for(Contact)
        contact = Contact(cid="1", name="Ada")
        cache.add(contact)

        object.__setattr__(contact, "cid", None)
        with pytest.raises(IncorrectUsageError) as exc:
            cache.remove(contact)

        assert "`Contact`" in str(exc.value)
        assert cache.get(cache.key_for(Contact, "1")).name == "Ada"


class TestCacheAcceptsAFalsyIdentifier:
    def test_zero_id_is_added_and_removed(self, test_domain):
        test_domain.register(Counter)

        test_domain.init(traverse=False)
        cache = test_domain.cache_for(Counter)
        key = cache.key_for(Counter, 0)

        cache.add(Counter(cid=0, name="zero"))
        assert cache.get(key).name == "zero"

        cache.remove(Counter(cid=0, name="zero"))
        assert cache.get(key) is None

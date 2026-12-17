"""A cache-backed projection needs an identifier that is set before it is cached.

A cache never assigns an identifier. A database-assigned one stays `None`, and
every entry would share one key.
"""

import pytest

from protean import Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Auto, Identifier, Integer, String


class CachedLog(Projection, cache="default"):
    entry = Auto(identifier=True, increment=True)
    message = String()


class BaseLog(Projection, abstract=True, cache="default"):
    entry = Auto(identifier=True, increment=True)


class AuditLog(BaseLog, Projection, cache="default"):
    message = String()


class CachedLogWithGeneratedIdentifier(Projection, cache="default"):
    entry = Auto(identifier=True)
    message = String()


class DbLog(Projection, database="default"):
    entry = Auto(identifier=True, increment=True)
    message = String()


class Contact(Projection, cache="default"):
    cid = Identifier(identifier=True)
    name = String()


class Counter(Projection, cache="default"):
    cid = Integer(identifier=True)
    name = String()


def _none_keys(test_domain) -> list[str]:
    return [
        key
        for key in test_domain.caches["default"].get_connection()
        if key.endswith(":::None")
    ]


class TestRegistrationRejectsADatabaseAssignedIdentifier:
    def test_cache_class_keyword_raises_on_register(self, test_domain):
        """Registering a cached class with a database-assigned identifier raises."""
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CachedLog)

        message = str(exc.value)
        assert "`CachedLog`" in message
        assert "`entry`" in message
        assert "Auto(identifier=True)" in message
        assert "Identifier(identifier=True)" in message
        assert "pass the identifier when you create the projection" in message

    def test_register_with_cache_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CachedLog)

        assert "`CachedLog`" in str(exc.value)
        assert "`entry`" in str(exc.value)

    def test_subclass_of_an_abstract_base_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(AuditLog)

        assert "`AuditLog`" in str(exc.value)
        assert "`entry`" in str(exc.value)

    def test_decorated_abstract_base_with_cache_registers(self, test_domain):
        """The decorator registers an abstract cached base whose identifier a database assigns."""

        @test_domain.projection(abstract=True, cache="default")
        class DecoratedBaseLog(Projection):
            entry = Auto(identifier=True, increment=True)

        assert DecoratedBaseLog.meta_.abstract is True

    def test_generated_identifier_with_cache_registers(self, test_domain):
        test_domain.register(CachedLogWithGeneratedIdentifier)

        assert CachedLogWithGeneratedIdentifier.meta_.cache == "default"


class TestDatabaseBackedProjectionKeepsIncrement:
    def test_two_saves_get_distinct_identifiers(self, test_domain):
        test_domain.register(DbLog)

        test_domain.init(traverse=False)

        repo = test_domain.repository_for(DbLog)
        one = repo.add(DbLog(message="one"))
        two = repo.add(DbLog(message="two"))

        assert one.entry is not None
        assert two.entry is not None
        assert one.entry != two.entry
        assert repo.get(one.entry).message == "one"
        assert repo.get(two.entry).message == "two"


class TestCacheRejectsAMissingIdentifier:
    @pytest.fixture
    def unsaved_log(self, test_domain):
        test_domain.register(DbLog)

        test_domain.init(traverse=False)
        log = DbLog(message="one")
        assert log.entry is None
        return log

    def test_add_raises_and_writes_nothing(self, test_domain, unsaved_log):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.caches["default"].add(unsaved_log)

        assert "`DbLog`" in str(exc.value)
        assert "`entry`" in str(exc.value)
        assert _none_keys(test_domain) == []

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

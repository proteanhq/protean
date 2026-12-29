import pytest

from protean import Aggregate
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.utils import _fully_qualified_name


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


class UserWithDatabase(Aggregate, database="foobar"):
    name: str | None = field(max_length=50, default=None)


class Cat(Aggregate, database="foobar"):
    name: str | None = field(max_length=50, default=None)


class TestAggregateRegistration:
    def test_manual_registration_of_aggregate(self, test_domain):
        test_domain.register(User)

        assert _fully_qualified_name(User) in test_domain.registry.aggregates

    def test_database_class_keyword_is_kept_on_registration(self, test_domain):
        test_domain.register(UserWithDatabase)

        assert UserWithDatabase.meta_.database == "foobar"
        assert "database_model" not in dict(UserWithDatabase.meta_)

    def test_database_class_keyword_sets_the_provider(self, test_domain):
        test_domain.register(UserWithDatabase)

        assert UserWithDatabase.meta_.database == "foobar"

    def test_database_class_keyword_on_another_aggregate(self, test_domain):
        test_domain.register(Cat)

        assert Cat.meta_.database == "foobar"


class TestDatabaseModelOptionIsRejected:
    """A custom model is registered with ``@domain.database_model(part_of=...)``.

    Aggregates take no ``database_model`` option, so passing one raises instead
    of being silently ignored.
    """

    def test_manual_registration_with_database_model_raises(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(User, database_model="UserModel")

        assert "Unknown option" in str(exc.value)
        assert "database_model" in str(exc.value)

    def test_database_model_class_keyword_raises(self):
        """A ``database_model`` class keyword raises at class creation."""
        with pytest.raises(ConfigurationError) as exc:

            class User(Aggregate, database="foobar", database_model="UserModel"):
                name: str | None = field(max_length=50, default=None)

        assert "Unknown class keyword" in str(exc.value)
        assert "database_model" in str(exc.value)

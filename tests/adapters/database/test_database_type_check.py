from collections.abc import Iterator

import pytest

from protean import Aggregate, DatabaseModel, Repository
from protean.adapters.database.memory import MemoryDatabase
from protean.exceptions import ConfigurationError
from protean.fields import String
from protean.infra.registry import databases


class CustomTypeDatabase(MemoryDatabase):
    database_type = "customdb"


class IntegerTypeDatabase(MemoryDatabase):
    database_type = 5  # type: ignore[assignment]


def __getattr__(name: str) -> object:
    # The registry reads an adapter class with ``getattr`` on its module, so
    # this stands in for an adapter module that raises a non-import error.
    if name == "ExplodingDatabase":
        raise RuntimeError("the adapter module is broken")
    raise AttributeError(name)


@pytest.fixture(autouse=True)
def registered_adapters() -> Iterator[None]:
    """Register a custom adapter and one whose module does not import.

    Entry-point discovery is left undone, so the check under test must load
    the built-in adapters itself. The registry is restored afterwards.
    """
    saved = databases.list()
    saved_discovered = databases._discovered
    databases.clear()
    databases._discovered = False
    databases.register("custom", f"{__name__}.CustomTypeDatabase")
    databases.register("uninstalled", "tests.no_such_module.UninstalledDatabase")
    databases.register("exploding", f"{__name__}.ExplodingDatabase")
    databases.register("integer", f"{__name__}.IntegerTypeDatabase")
    yield
    databases.clear()
    for name, path in saved.items():
        databases._paths[name] = path
    databases._discovered = saved_discovered


class Account(Aggregate):
    name = String()


def build_account_repository(database_type: object = "ALL") -> type[Repository]:
    """Return a fresh ``AccountRepository`` of ``Account`` for ``database_type``."""

    class AccountRepository(Repository, part_of=Account, database_type=database_type):
        pass

    return AccountRepository


def build_account_model(database_type: str | None = None) -> type[DatabaseModel]:
    """Return a fresh ``AccountModel`` of ``Account`` for ``database_type``."""

    class AccountModel(DatabaseModel, part_of=Account, database_type=database_type):
        pass

    return AccountModel


@pytest.fixture
def aggregate(test_domain):
    test_domain.register(Account)

    return Account


class TestRepository:
    def test_all_passes(self, test_domain, aggregate):
        test_domain.register(build_account_repository())

        test_domain.init(traverse=False)

    def test_a_built_in_type_passes(self, test_domain, aggregate):
        test_domain.register(build_account_repository("postgresql"))

        test_domain.init(traverse=False)

    def test_a_custom_adapter_type_passes(self, test_domain, aggregate):
        test_domain.register(build_account_repository("customdb"))

        test_domain.init(traverse=False)

    def test_the_name_of_an_adapter_that_fails_to_load_passes(
        self, test_domain, aggregate
    ):
        test_domain.register(build_account_repository("uninstalled"))

        test_domain.init(traverse=False)

    def test_an_unknown_type_raises(self, test_domain, aggregate):
        test_domain.register(build_account_repository("nosuchdb"))

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = exc.value.args[0]
        assert message.startswith(
            "`AccountRepository` declares database_type `nosuchdb`, which no "
            "registered database adapter provides. Use `ALL` or one of: "
        )
        accepted = message.rpartition("one of: ")[2].split(", ")
        assert {
            "customdb",
            "exploding",
            "integer",
            "memory",
            "postgresql",
            "uninstalled",
        } <= set(accepted)
        assert "5" not in accepted

    def test_a_built_in_type_whose_extra_is_missing_passes(
        self, test_domain, aggregate
    ):
        # Discovery marked done with only the memory adapter registered stands
        # in for an install where the SQLAlchemy entry points registered nothing.
        databases._discovered = True
        databases.register("memory", "protean.adapters.database.memory.MemoryDatabase")
        assert "postgresql" not in databases.list()

        test_domain.register(build_account_repository("postgresql"))

        test_domain.init(traverse=False)

    def test_the_name_of_an_adapter_whose_module_raises_passes(
        self, test_domain, aggregate
    ):
        test_domain.register(build_account_repository("exploding"))

        test_domain.init(traverse=False)

    def test_a_non_string_type_raises(self, test_domain, aggregate):
        test_domain.register(build_account_repository(["postgresql"]))

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0].startswith(
            "`AccountRepository` declares database_type `['postgresql']`, which "
            "no registered database adapter provides."
        )

    def test_check_reports_an_unknown_type(self, test_domain, aggregate):
        test_domain.register(build_account_repository("postgress"))

        report = test_domain.check(traverse=False)

        assert report["status"] == "fail"
        assert [error["element"] for error in report["errors"]] == [
            "_validate_database_types"
        ]
        assert report["errors"][0]["message"].startswith(
            "`AccountRepository` declares database_type `postgress`"
        )


class TestRegistrationAfterInit:
    def test_an_unknown_type_raises_and_does_not_register(self, test_domain, aggregate):
        test_domain.init(traverse=False)
        repository = build_account_repository("nosuchdb")

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(repository)

        assert exc.value.args[0].startswith(
            "`AccountRepository` declares database_type `nosuchdb`"
        )
        assert test_domain.registry.repositories == {}

    def test_a_known_type_registers(self, test_domain, aggregate):
        test_domain.init(traverse=False)

        repository = build_account_repository("customdb")
        test_domain.register(repository)

        assert list(test_domain.registry.repositories) == [
            f"{__name__}.build_account_repository.<locals>.AccountRepository"
        ]

    def test_an_unknown_model_type_raises(self, test_domain, aggregate):
        test_domain.init(traverse=False)
        model = build_account_model("nosuchdb")

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(model)

        assert exc.value.args[0].startswith(
            "`AccountModel` declares database_type `nosuchdb`, which no "
            "registered database adapter provides. Leave it unset or use one of: "
        )

    def test_an_unknown_type_registered_before_init_is_not_checked_at_registration(
        self, test_domain, aggregate
    ):
        test_domain.register(build_account_repository("nosuchdb"))

        assert len(test_domain.registry.repositories) == 1


class TestDatabaseModel:
    def test_an_unset_type_passes(self, test_domain, aggregate):
        test_domain.register(build_account_model())

        test_domain.init(traverse=False)

    def test_a_custom_adapter_type_passes(self, test_domain, aggregate):
        test_domain.register(build_account_model("customdb"))

        test_domain.init(traverse=False)

    def test_an_unknown_type_raises(self, test_domain, aggregate):
        test_domain.register(build_account_model("nosuchdb"))

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0].startswith(
            "`AccountModel` declares database_type `nosuchdb`"
        )

    def test_all_raises_on_a_model(self, test_domain, aggregate):
        test_domain.register(build_account_model("ALL"))

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0].startswith(
            "`AccountModel` declares database_type `ALL`"
        )

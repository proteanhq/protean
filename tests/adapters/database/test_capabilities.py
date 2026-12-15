import pytest

from protean.infra.database import Database
from protean.port.dao import REQUIRED_LOOKUPS
from protean.port.database import DatabaseCapabilities
from tests.shared import provider_adapter


class TestDatabaseCapabilities:
    def test_individual_capabilities_are_truthy(self):
        assert DatabaseCapabilities.CRUD
        assert DatabaseCapabilities.FILTER
        assert DatabaseCapabilities.BULK_OPERATIONS
        assert DatabaseCapabilities.ORDERING
        assert DatabaseCapabilities.TRANSACTIONS
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS
        assert DatabaseCapabilities.OPTIMISTIC_LOCKING
        assert DatabaseCapabilities.RAW_QUERIES
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT
        assert DatabaseCapabilities.CONNECTION_POOLING
        assert DatabaseCapabilities.NATIVE_JSON
        assert DatabaseCapabilities.NATIVE_ARRAY
        assert DatabaseCapabilities.NATIVE_CLAIM
        assert DatabaseCapabilities.BOUNDED_DELETE
        assert DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES

    def test_capability_combination(self):
        combined = DatabaseCapabilities.CRUD | DatabaseCapabilities.FILTER
        assert DatabaseCapabilities.CRUD in combined
        assert DatabaseCapabilities.FILTER in combined
        assert DatabaseCapabilities.TRANSACTIONS not in combined

    def test_basic_storage_capability_set(self):
        caps = DatabaseCapabilities.BASIC_STORAGE
        assert DatabaseCapabilities.CRUD in caps
        assert DatabaseCapabilities.FILTER in caps
        assert DatabaseCapabilities.BULK_OPERATIONS in caps
        assert DatabaseCapabilities.ORDERING in caps

        assert DatabaseCapabilities.TRANSACTIONS not in caps
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS not in caps
        assert DatabaseCapabilities.RAW_QUERIES not in caps
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT not in caps

    def test_relational_capability_set(self):
        caps = DatabaseCapabilities.RELATIONAL
        assert DatabaseCapabilities.CRUD in caps
        assert DatabaseCapabilities.FILTER in caps
        assert DatabaseCapabilities.BULK_OPERATIONS in caps
        assert DatabaseCapabilities.ORDERING in caps
        assert DatabaseCapabilities.TRANSACTIONS in caps
        assert DatabaseCapabilities.OPTIMISTIC_LOCKING in caps
        assert DatabaseCapabilities.RAW_QUERIES in caps
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT in caps
        assert DatabaseCapabilities.CONNECTION_POOLING in caps

        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS not in caps
        assert DatabaseCapabilities.NATIVE_JSON not in caps
        assert DatabaseCapabilities.NATIVE_ARRAY not in caps

    def test_document_store_capability_set(self):
        caps = DatabaseCapabilities.DOCUMENT_STORE
        assert DatabaseCapabilities.CRUD in caps
        assert DatabaseCapabilities.FILTER in caps
        assert DatabaseCapabilities.BULK_OPERATIONS in caps
        assert DatabaseCapabilities.ORDERING in caps
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT in caps
        assert DatabaseCapabilities.OPTIMISTIC_LOCKING in caps

        assert DatabaseCapabilities.TRANSACTIONS not in caps
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS not in caps
        assert DatabaseCapabilities.RAW_QUERIES not in caps
        assert DatabaseCapabilities.CONNECTION_POOLING not in caps

    def test_in_memory_capability_set(self):
        caps = DatabaseCapabilities.IN_MEMORY
        assert DatabaseCapabilities.CRUD in caps
        assert DatabaseCapabilities.FILTER in caps
        assert DatabaseCapabilities.BULK_OPERATIONS in caps
        assert DatabaseCapabilities.ORDERING in caps
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS in caps
        assert DatabaseCapabilities.OPTIMISTIC_LOCKING in caps
        assert DatabaseCapabilities.RAW_QUERIES in caps

        assert DatabaseCapabilities.TRANSACTIONS not in caps
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT not in caps
        assert DatabaseCapabilities.CONNECTION_POOLING not in caps

    def test_convenience_set_completeness(self):
        assert DatabaseCapabilities.BASIC_STORAGE == (
            DatabaseCapabilities.CRUD
            | DatabaseCapabilities.FILTER
            | DatabaseCapabilities.BULK_OPERATIONS
            | DatabaseCapabilities.ORDERING
        )

        assert DatabaseCapabilities.RELATIONAL == (
            DatabaseCapabilities.BASIC_STORAGE
            | DatabaseCapabilities.TRANSACTIONS
            | DatabaseCapabilities.OPTIMISTIC_LOCKING
            | DatabaseCapabilities.RAW_QUERIES
            | DatabaseCapabilities.SCHEMA_MANAGEMENT
            | DatabaseCapabilities.CONNECTION_POOLING
        )

        assert DatabaseCapabilities.DOCUMENT_STORE == (
            DatabaseCapabilities.BASIC_STORAGE
            | DatabaseCapabilities.SCHEMA_MANAGEMENT
            | DatabaseCapabilities.OPTIMISTIC_LOCKING
        )

        assert DatabaseCapabilities.IN_MEMORY == (
            DatabaseCapabilities.BASIC_STORAGE
            | DatabaseCapabilities.SIMULATED_TRANSACTIONS
            | DatabaseCapabilities.OPTIMISTIC_LOCKING
            | DatabaseCapabilities.RAW_QUERIES
        )

    def test_basic_storage_is_subset_of_relational(self):
        basic = DatabaseCapabilities.BASIC_STORAGE
        relational = DatabaseCapabilities.RELATIONAL
        assert (relational & basic) == basic

    def test_basic_storage_is_subset_of_document_store(self):
        basic = DatabaseCapabilities.BASIC_STORAGE
        document = DatabaseCapabilities.DOCUMENT_STORE
        assert (document & basic) == basic

    def test_basic_storage_is_subset_of_in_memory(self):
        basic = DatabaseCapabilities.BASIC_STORAGE
        in_memory = DatabaseCapabilities.IN_MEMORY
        assert (in_memory & basic) == basic

    def test_capability_subtraction(self):
        relational = DatabaseCapabilities.RELATIONAL
        without_transactions = relational & ~DatabaseCapabilities.TRANSACTIONS

        assert DatabaseCapabilities.CRUD in without_transactions
        assert DatabaseCapabilities.TRANSACTIONS not in without_transactions
        assert DatabaseCapabilities.RAW_QUERIES in without_transactions

    def test_orthogonal_capabilities(self):
        """Broker capability sets form a strict hierarchy, and database capability sets do not.

        DOCUMENT_STORE has SCHEMA_MANAGEMENT without TRANSACTIONS.
        """
        document = DatabaseCapabilities.DOCUMENT_STORE
        in_memory = DatabaseCapabilities.IN_MEMORY

        assert DatabaseCapabilities.SCHEMA_MANAGEMENT in document
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT not in in_memory

        assert DatabaseCapabilities.RAW_QUERIES in in_memory
        assert DatabaseCapabilities.RAW_QUERIES not in document

        assert (document & in_memory) != document
        assert (document & in_memory) != in_memory

    def test_capability_union(self):
        combined = (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.NATIVE_JSON
            | DatabaseCapabilities.NATIVE_ARRAY
        )
        assert DatabaseCapabilities.TRANSACTIONS in combined
        assert DatabaseCapabilities.NATIVE_JSON in combined
        assert DatabaseCapabilities.NATIVE_ARRAY in combined

    def test_capability_intersection(self):
        relational = DatabaseCapabilities.RELATIONAL
        document = DatabaseCapabilities.DOCUMENT_STORE

        common = relational & document
        assert DatabaseCapabilities.CRUD in common
        assert DatabaseCapabilities.SCHEMA_MANAGEMENT in common
        assert DatabaseCapabilities.OPTIMISTIC_LOCKING in common
        assert DatabaseCapabilities.TRANSACTIONS not in common

    def test_capability_checking_methods(self):
        """``in`` checks one flag or all of a set; ``&`` checks any of a set."""
        in_memory = DatabaseCapabilities.IN_MEMORY

        assert DatabaseCapabilities.CRUD in in_memory
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS in in_memory
        assert DatabaseCapabilities.TRANSACTIONS not in in_memory

        basic = DatabaseCapabilities.CRUD | DatabaseCapabilities.FILTER
        assert basic in in_memory

        mixed = (
            DatabaseCapabilities.TRANSACTIONS
            | DatabaseCapabilities.SIMULATED_TRANSACTIONS
        )
        assert in_memory & mixed

        assert mixed not in in_memory

    def test_claim_and_delete_flags_are_in_no_tier(self):
        """A provider opts into each claim and delete flag on its own."""
        claim_and_delete = (
            DatabaseCapabilities.NATIVE_CLAIM,
            DatabaseCapabilities.BOUNDED_DELETE,
            DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES,
        )
        tiers = (
            DatabaseCapabilities.BASIC_STORAGE,
            DatabaseCapabilities.RELATIONAL,
            DatabaseCapabilities.DOCUMENT_STORE,
            DatabaseCapabilities.IN_MEMORY,
        )
        for flag in claim_and_delete:
            for tier in tiers:
                assert flag not in tier, f"{flag.name} is in {tier.name}"


def _declared_capabilities(provider_cls):
    # ``capabilities`` reads nothing from the instance, so skipping
    # ``__init__`` checks the declaration without a driver or a server.
    return object.__new__(provider_cls).capabilities


# Every single-bit member of ``DatabaseCapabilities``, listed flag by flag for
# each built-in provider class. A tier change or a new flag shows up here.
_YES, _NO = True, False
_DECLARED_CAPABILITIES: dict[str, dict[str, bool]] = {
    "MemoryDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _NO,
        "SIMULATED_TRANSACTIONS": _YES,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _NO,
        "CONNECTION_POOLING": _NO,
        "SCHEMA_MIGRATIONS": _NO,
        "NATIVE_JSON": _NO,
        "NATIVE_ARRAY": _NO,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _YES,
        "FILTERED_CLAIM_CANDIDATES": _NO,
        "INSERT_IF_ABSENT": _YES,
    },
    "SADatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _YES,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _YES,
        "SCHEMA_MIGRATIONS": _YES,
        "NATIVE_JSON": _NO,
        "NATIVE_ARRAY": _NO,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _NO,
        "FILTERED_CLAIM_CANDIDATES": _NO,
        "INSERT_IF_ABSENT": _NO,
    },
    "PostgresqlDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _YES,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _YES,
        "SCHEMA_MIGRATIONS": _YES,
        "NATIVE_JSON": _YES,
        "NATIVE_ARRAY": _YES,
        "NATIVE_CLAIM": _YES,
        "BOUNDED_DELETE": _YES,
        "FILTERED_CLAIM_CANDIDATES": _YES,
        "INSERT_IF_ABSENT": _YES,
    },
    "SqliteDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _YES,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _YES,
        "SCHEMA_MIGRATIONS": _YES,
        "NATIVE_JSON": _NO,
        "NATIVE_ARRAY": _NO,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _YES,
        "FILTERED_CLAIM_CANDIDATES": _YES,
        "INSERT_IF_ABSENT": _YES,
    },
    "MssqlDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _YES,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _YES,
        "SCHEMA_MIGRATIONS": _YES,
        "NATIVE_JSON": _YES,
        "NATIVE_ARRAY": _YES,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _YES,
        "FILTERED_CLAIM_CANDIDATES": _YES,
        "INSERT_IF_ABSENT": _YES,
    },
    "MysqlDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _YES,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _YES,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _YES,
        "SCHEMA_MIGRATIONS": _YES,
        "NATIVE_JSON": _YES,
        "NATIVE_ARRAY": _NO,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _NO,
        "FILTERED_CLAIM_CANDIDATES": _YES,
        "INSERT_IF_ABSENT": _YES,
    },
    "ESDatabase": {
        "CRUD": _YES,
        "FILTER": _YES,
        "BULK_OPERATIONS": _YES,
        "ORDERING": _YES,
        "TRANSACTIONS": _NO,
        "SIMULATED_TRANSACTIONS": _NO,
        "OPTIMISTIC_LOCKING": _YES,
        "RAW_QUERIES": _NO,
        "SCHEMA_MANAGEMENT": _YES,
        "CONNECTION_POOLING": _NO,
        "SCHEMA_MIGRATIONS": _NO,
        "NATIVE_JSON": _NO,
        "NATIVE_ARRAY": _NO,
        "NATIVE_CLAIM": _NO,
        "BOUNDED_DELETE": _YES,
        "FILTERED_CLAIM_CANDIDATES": _NO,
        "INSERT_IF_ABSENT": _NO,
    },
}


def _provider_class(class_name):
    if class_name == "MemoryDatabase":
        from protean.adapters.database.memory import MemoryDatabase

        return MemoryDatabase
    if class_name == "ESDatabase":
        pytest.importorskip("elasticsearch", reason="Elasticsearch not available")
        from protean.adapters.database.elasticsearch import ESDatabase

        return ESDatabase
    pytest.importorskip("sqlalchemy", reason="SQLAlchemy not available")
    from protean.adapters.database import sqlalchemy

    if class_name == "SADatabase":
        # SADatabase is abstract, so read its declaration through a subclass
        # that adds only the dialect hooks and inherits ``capabilities``.
        class _InheritsSADatabase(sqlalchemy.SADatabase):
            def _get_database_specific_engine_args(self):
                return {}

            def _get_database_specific_session_args(self):
                return {}

            def _execute_database_specific_connection_statements(self, conn):
                return conn

        return _InheritsSADatabase
    return getattr(sqlalchemy, class_name)


def _expected_capabilities(class_name):
    expected = DatabaseCapabilities(0)
    for flag_name, declared in _DECLARED_CAPABILITIES[class_name].items():
        if declared:
            expected |= DatabaseCapabilities[flag_name]
    return expected


class TestProviderDeclaredCapabilities:
    """Each built-in provider class declares exactly the flags in the table."""

    @pytest.mark.parametrize("class_name", sorted(_DECLARED_CAPABILITIES))
    def test_provider_declares_exactly_its_row(self, class_name):
        capabilities = _declared_capabilities(_provider_class(class_name))

        assert capabilities == _expected_capabilities(class_name)

    @pytest.mark.parametrize("class_name", sorted(_DECLARED_CAPABILITIES))
    def test_row_names_every_flag(self, class_name):
        single_bit_flags = {flag.name for flag in DatabaseCapabilities}
        assert single_bit_flags, "DatabaseCapabilities has no members"

        assert set(_DECLARED_CAPABILITIES[class_name]) == single_bit_flags


class TestProviderCapabilityChecks:
    """Check a configured provider's capabilities with ``in`` and ``&``."""

    def test_the_service_has_no_capability_helpers(self):
        for name in ("has_capability", "has_all_capabilities", "has_any_capability"):
            assert not hasattr(Database, name), name

    def test_every_provider_has_basic_storage(self, test_domain):
        provider = test_domain.databases["default"]

        assert DatabaseCapabilities.BASIC_STORAGE in provider.capabilities

    def test_every_provider_has_real_or_simulated_transactions_but_not_both(
        self, test_domain
    ):
        provider = test_domain.databases["default"]
        either = (
            DatabaseCapabilities.TRANSACTIONS
            | DatabaseCapabilities.SIMULATED_TRANSACTIONS
        )

        # Elasticsearch declares neither, so the check only holds where
        # the provider has any transaction support at all.
        if provider.capabilities & either:
            assert either not in provider.capabilities


class TestRequiredLookups:
    def test_required_lookups_is_frozenset(self):
        assert isinstance(REQUIRED_LOOKUPS, frozenset)

    def test_required_lookups_contains_expected_entries(self):
        expected = {
            "exact",
            "iexact",
            "contains",
            "icontains",
            "startswith",
            "endswith",
            "gt",
            "gte",
            "lt",
            "lte",
            "in",
            "isnull",
        }
        assert expected == REQUIRED_LOOKUPS

    def test_the_service_does_not_carry_the_constant(self):
        assert not hasattr(Database, "REQUIRED_LOOKUPS")

    def test_memory_provider_has_all_required_lookups(self):
        from protean.adapters.database.memory import MemoryDatabase

        assert set(MemoryDatabase.get_lookups()) >= REQUIRED_LOOKUPS

    def test_sa_provider_has_all_required_lookups(self):
        pytest.importorskip("sqlalchemy", reason="SQLAlchemy not available")
        from protean.adapters.database.sqlalchemy import SADatabase

        assert set(SADatabase.get_lookups()) >= REQUIRED_LOOKUPS

    def test_es_provider_has_all_required_lookups(self):
        pytest.importorskip("elasticsearch", reason="Elasticsearch not available")
        from protean.adapters.database.elasticsearch import ESDatabase

        assert set(ESDatabase.get_lookups()) >= REQUIRED_LOOKUPS

    def test_current_provider_has_all_required_lookups(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        assert set(provider.get_lookups()) >= REQUIRED_LOOKUPS


class TestSchemaMigrationsCapability:
    """``SCHEMA_MIGRATIONS`` is left out of ``RELATIONAL`` and gates ``schema_migrator``."""

    def test_flag_is_not_part_of_relational(self):
        assert (
            DatabaseCapabilities.SCHEMA_MIGRATIONS
            not in DatabaseCapabilities.RELATIONAL
        )

    def test_schema_migrator_on_memory_provider_raises(self, tmp_path):
        from protean.adapters.database.memory import MemoryDatabase
        from protean.domain import Domain
        from protean.exceptions import NotSupportedError
        from protean.infra.database import Database

        domain = Domain(name="Memory migrations")
        adapter = MemoryDatabase("default", domain, {"provider": "memory"})
        provider = Database(domain, "default", adapter)

        with pytest.raises(NotSupportedError, match="does not support schema"):
            provider.schema_migrator(tmp_path / "migrations")
        assert not (tmp_path / "migrations").exists()

    def test_declaring_the_flag_without_the_port_is_refused(self):
        from protean.adapters.database.memory import MemoryDatabase
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError
        from protean.infra.database import Database

        class DeclaresOnly(MemoryDatabase):
            @property
            def capabilities(self):
                return (
                    DatabaseCapabilities.IN_MEMORY
                    | DatabaseCapabilities.SCHEMA_MIGRATIONS
                )

        domain = Domain(name="Declares only")
        adapter = DeclaresOnly("default", domain, {"provider": "memory"})

        with pytest.raises(
            ConfigurationError, match="does not subclass SchemaMigrationDatabasePort"
        ):
            Database(domain, "default", adapter)


class TestDeclaredCapabilitiesConformanceTest:
    """The suite's declared-row test checks built-in providers only."""

    def test_a_provider_outside_protean_is_skipped(self):
        from protean.adapters.database.memory import MemoryDatabase
        from protean.domain import Domain
        from tests.conformance.database.test_declared_capabilities import (
            test_configured_provider_declares_its_row,
        )

        class ThirdPartyDatabase(MemoryDatabase):
            pass

        adapter = ThirdPartyDatabase(
            "default", Domain(name="Third party"), {"provider": "memory"}
        )

        with pytest.raises(pytest.skip.Exception, match="ThirdPartyDatabase"):
            test_configured_provider_declares_its_row(adapter)

    def test_a_built_in_provider_is_checked_against_its_row(self):
        from protean.adapters.database.memory import MemoryDatabase
        from protean.domain import Domain
        from tests.conformance.database.test_declared_capabilities import (
            test_configured_provider_declares_its_row,
        )

        adapter = MemoryDatabase(
            "default", Domain(name="Built in"), {"provider": "memory"}
        )

        test_configured_provider_declares_its_row(adapter)

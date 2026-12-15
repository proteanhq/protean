import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.fields import HasMany, Identifier, Integer, String
from protean.port.database import DatabaseCapabilities
from tests.shared import provider_adapter


class SchemaUser(BaseAggregate):
    name: String(max_length=100, required=True)
    email: String(max_length=255, required=True)


class SchemaOrder(BaseAggregate):
    customer_name: String(max_length=100, required=True)
    total: Integer(default=0)
    line_items = HasMany("SchemaLineItem")


class SchemaLineItem(BaseEntity):
    sku: String(max_length=50, required=True)
    quantity: Integer(default=1)


class SchemaEventSourcedOrder(BaseAggregate):
    name: String(max_length=100, required=True)
    items = HasMany("SchemaEventSourcedItem")


class SchemaEventSourcedItem(BaseEntity):
    sku: String(max_length=50, required=True)


class SchemaCachedLeaderboard(BaseProjection):
    entry_id: Identifier(identifier=True)
    score: Integer()


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.SCHEMA_MANAGEMENT)
class TestCreateDatabaseArtifacts:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(SchemaUser)

    def test_create_artifacts_enables_persistence(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        try:
            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Alice", email="alice@example.com")
            )

            results = test_domain.repository_for(SchemaUser)._dao.query.all()
            assert results.total == 1
            assert results.first.name == "Alice"
        finally:
            provider.drop_schema()

    def test_create_artifacts_is_idempotent(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        try:
            provider.create_schema()
            provider.create_schema()

            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Bob", email="bob@example.com")
            )
            assert test_domain.repository_for(SchemaUser)._dao.query.all().total == 1
        finally:
            provider.drop_schema()

    def test_create_artifacts_for_multiple_aggregates(self, test_domain):
        test_domain.register(SchemaOrder)
        test_domain.register(SchemaLineItem, part_of=SchemaOrder)
        test_domain.init(traverse=False)

        provider = provider_adapter(test_domain, "default")

        try:
            provider.create_schema()

            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Alice", email="alice@example.com")
            )
            test_domain.repository_for(SchemaOrder).add(
                SchemaOrder(customer_name="Bob", total=100)
            )

            assert test_domain.repository_for(SchemaUser)._dao.query.all().total == 1
            assert test_domain.repository_for(SchemaOrder)._dao.query.all().total == 1
        finally:
            provider.drop_schema()


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.SCHEMA_MANAGEMENT)
class TestCreateArtifactsSkipsElementsStoredElsewhere:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(SchemaUser)
        test_domain.register(SchemaEventSourcedOrder, event_sourced=True)
        test_domain.register(SchemaEventSourcedItem, part_of=SchemaEventSourcedOrder)
        test_domain.register(SchemaCachedLeaderboard, cache="default")
        test_domain.init(traverse=False)

    def test_create_schema_succeeds_with_event_sourced_and_cached_elements(
        self, test_domain
    ):
        provider = provider_adapter(test_domain, "default")

        try:
            provider.create_schema()

            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Alice", email="alice@example.com")
            )
            assert test_domain.repository_for(SchemaUser)._dao.query.all().total == 1
        finally:
            provider.drop_schema()


@pytest.mark.requires(DatabaseCapabilities.SCHEMA_MANAGEMENT)
class TestDropDatabaseArtifacts:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(SchemaUser)

    def test_drop_artifacts_is_idempotent(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        provider.drop_schema()
        provider.drop_schema()

    def test_has_table_true_after_create(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        try:
            provider.create_schema()
            dao = test_domain.repository_for(SchemaUser)._dao
            assert dao.has_table() is True
        finally:
            provider.drop_schema()

    def test_has_table_false_after_drop(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        provider.drop_schema()

        dao = test_domain.repository_for(SchemaUser)._dao
        assert dao.has_table() is False


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.SCHEMA_MANAGEMENT)
class TestDomainSchemaHelpers:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(SchemaUser)

    def test_setup_database_creates_artifacts(self, test_domain):
        test_domain.setup_database()

        try:
            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Alice", email="alice@example.com")
            )
            assert test_domain.repository_for(SchemaUser)._dao.query.all().total == 1
        finally:
            test_domain.drop_database()

    def test_drop_database_delegates_to_provider(self, test_domain):
        test_domain.setup_database()
        test_domain.drop_database()

        dao = test_domain.repository_for(SchemaUser)._dao
        assert dao.has_table() is False

    def test_setup_database_is_idempotent(self, test_domain):
        try:
            test_domain.setup_database()
            test_domain.setup_database()

            test_domain.repository_for(SchemaUser).add(
                SchemaUser(name="Alice", email="alice@example.com")
            )
            assert test_domain.repository_for(SchemaUser)._dao.query.all().total == 1
        finally:
            test_domain.drop_database()

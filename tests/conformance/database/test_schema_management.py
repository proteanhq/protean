import pytest

from protean import Aggregate, Entity, Projection
from protean.fields import auto, field
from protean.port.database import DatabaseCapabilities
from tests.shared import provider_adapter


class SchemaUser(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=255)


class SchemaOrder(Aggregate):
    customer_name: str = field(max_length=100)
    total: int = 0
    line_items: list["SchemaLineItem"] = field(default_factory=list)


class SchemaLineItem(Entity, part_of=SchemaOrder):
    sku: str = field(max_length=50)
    quantity: int = 1


class SchemaEventSourcedOrder(Aggregate, event_sourced=True):
    name: str = field(max_length=100)
    items: list["SchemaEventSourcedItem"] = field(default_factory=list)


class SchemaEventSourcedItem(Entity, part_of=SchemaEventSourcedOrder):
    sku: str = field(max_length=50)


class SchemaCachedLeaderboard(Projection, cache="default"):
    entry_id: str = auto(identifier=True)
    score: int | None = None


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
        test_domain.register(SchemaLineItem)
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
        test_domain.register(SchemaEventSourcedOrder)
        test_domain.register(SchemaEventSourcedItem)
        test_domain.register(SchemaCachedLeaderboard)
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

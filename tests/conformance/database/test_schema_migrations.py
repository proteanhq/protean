import pytest

from protean import Aggregate
from protean.exceptions import NotSupportedError
from protean.fields import field
from protean.port.database import DatabaseCapabilities


class Ledger(Aggregate):
    name: str | None = field(max_length=20, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Ledger)


@pytest.mark.requires(DatabaseCapabilities.SCHEMA_MIGRATIONS)
class TestSchemaMigrations:
    def test_metadata_holds_the_table_of_each_registered_element(self, test_domain):
        metadata = test_domain.databases["default"].metadata

        assert [name for name in metadata.tables if name.endswith("ledger")]

    def test_the_migrator_keeps_its_history_in_the_given_folder(
        self, test_domain, tmp_path
    ):
        folder = tmp_path / "migrations"
        migrator = test_domain.databases["default"].schema_migrator(folder)

        migrator.init("conformance")

        assert folder.is_dir()


def test_a_provider_without_schema_migrations_refuses_a_migrator(test_domain, tmp_path):
    database = test_domain.databases["default"]
    if DatabaseCapabilities.SCHEMA_MIGRATIONS in database.capabilities:
        pytest.skip("the provider declares SCHEMA_MIGRATIONS")

    with pytest.raises(NotSupportedError):
        database.schema_migrator(tmp_path)

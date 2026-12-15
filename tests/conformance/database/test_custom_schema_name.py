import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.fields import String
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Customer(BaseAggregate):
    email: String(max_length=100)


class CustomerModel(BaseDatabaseModel):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(CustomerModel, part_of=Customer, schema_name="crm_customers")
    test_domain.init(traverse=False)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
)
class TestCustomSchemaName:
    def test_dao_uses_the_model_schema_name(self, test_domain):
        assert test_domain.repository_for(Customer)._dao.schema_name == "crm_customers"

    def test_has_table_finds_the_model_table(self, test_domain):
        assert test_domain.repository_for(Customer)._dao.has_table() is True

    def test_delete_all_removes_rows_from_the_model_table(self, test_domain):
        repo = test_domain.repository_for(Customer)
        repo.add(Customer(email="jane@example.com"))
        assert len(repo._dao.query.all().items) == 1

        repo._dao.delete_all()

        assert repo._dao.query.all().items == []

    def test_delete_top_removes_rows_from_the_model_table(self, test_domain):
        repo = test_domain.repository_for(Customer)
        repo.add(Customer(email="jane@example.com"))
        repo.add(Customer(email="john@example.com"))

        deleted = repo._dao.delete_top(Q(email="jane@example.com"), limit=10)

        assert deleted == 1
        assert [c.email for c in repo._dao.query.all().items] == ["john@example.com"]

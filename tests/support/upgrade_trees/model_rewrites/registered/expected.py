# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_customers",
):
    name = sa.Column("full_name")


def test_customer():
    d = Domain()
    d.register(Customer)
    d.register(CustomerModel)
    d.register(CustomerSqliteModel)
    d.init(traverse=False)

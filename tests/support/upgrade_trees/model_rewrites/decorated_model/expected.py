# isort: skip_file
import sqlalchemy as sql
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None
    nickname: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerCustomModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_customers",
):
    nickname = sql.Column(sql.Text)
    name = sql.Column("full_name")

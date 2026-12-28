# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerMysqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="mysql",
    indexes=[Index.from_sql("mariadb", "CREATE INDEX a ON customer (full_name)")],
):
    name = sa.Column("full_name")


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[Index.from_sql("mariadb", "CREATE INDEX a ON customer (full_name)")],
):
    pass

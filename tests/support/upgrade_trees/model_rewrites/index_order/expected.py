# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    name: str | None = None
    email: str | None = field(max_length=50, default=None)


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)")],
):
    name = sa.Column("full_name")

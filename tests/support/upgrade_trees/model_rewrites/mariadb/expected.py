from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    email: str | None = field(max_length=20, default=None)


class CustomerMysqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="mysql",
    indexes=[
        Index.from_sql("mysql", "CREATE INDEX b ON customer (email)"),
        Index.from_sql("mariadb", "CREATE INDEX a ON customer (email)"),
    ],
):
    pass

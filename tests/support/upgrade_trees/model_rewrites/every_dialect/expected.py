from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(
    Aggregate,
    indexes=[
        Index("email"),  # portable
        Index("name"),
    ],
):
    name: str | None = field(max_length=20, default=None)
    email: str | None = field(max_length=20, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
        Index.from_sql("postgresql", "CREATE INDEX b ON customer (email)"),
        Index.from_sql("mssql", "CREATE INDEX c ON customer (email)", name="c"),
        Index.from_sql(dialect="mysql", ddl="CREATE INDEX e ON customer (email)"),
        Index.from_sql("mariadb", "CREATE INDEX f ON customer (email)"),
    ],
):
    pass

from protean import Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
        Index.from_sql("postgresql", "CREATE INDEX b ON customer (email)"),
        Index("email"),  # portable
        Index.from_sql("mssql", "CREATE INDEX c ON customer (email)", name="c"),
        Index.from_sql(dialect="mysql", ddl="CREATE INDEX e ON customer (email)"),
        Index("name"),
        Index.from_sql("mariadb", "CREATE INDEX f ON customer (email)"),
    ],
)
class Customer:
    name = String(max_length=20)
    email = String(max_length=20)

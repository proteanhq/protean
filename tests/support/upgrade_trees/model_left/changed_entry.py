# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()
DDL = "CREATE INDEX a ON customer (email)"
SQL = {"a": "CREATE INDEX b ON customer (email)"}
slot = "function"


class Customer(
    Aggregate,
    indexes=[
        Index.from_sql("sqlite", DDL),
        Index.from_sql("sqlite", SQL["a"]),
    ],
):
    email = String(max_length=20)
    DDL = String(max_length=20)


slot = "between"


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    pass

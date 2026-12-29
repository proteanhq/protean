# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String


def make():
    d = Domain()
    ddl = "CREATE INDEX a ON customer (email)"
    kept = "CREATE INDEX b ON customer (email)"

    @d.aggregate(
        indexes=[
            Index.from_sql("sqlite", ddl),
            Index.from_sql("sqlite", kept),
        ]
    )
    class Customer(Aggregate):
        email = String(max_length=20)

    ddl = "CREATE INDEX z ON customer (email)"

    @d.database_model(part_of=Customer, database_type="sqlite")
    class CustomerSqliteModel(DatabaseModel):
        pass

    return ddl

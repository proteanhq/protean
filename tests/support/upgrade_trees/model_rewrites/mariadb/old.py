from protean import DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(indexes=[Index.from_sql("mariadb", "CREATE INDEX a ON customer (email)")])
class Customer:
    email = String(max_length=20)


class CustomerMysqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="mysql",
    indexes=[Index.from_sql("mysql", "CREATE INDEX b ON customer (email)")],
):
    pass

# isort: skip_file
from protean import DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=50, referenced_as="full_name")


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[Index.from_sql("mariadb", "CREATE INDEX a ON customer (full_name)")],
):
    pass

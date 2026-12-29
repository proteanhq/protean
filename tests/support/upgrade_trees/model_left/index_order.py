# isort: skip_file
from protean import Aggregate, Domain, Index
from protean.fields import String

d = Domain()


class Customer(
    Aggregate,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (full_name)")],
):
    name = String(referenced_as="full_name")

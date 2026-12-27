# isort: skip_file
from protean import Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=[Index.from_sql("postgresql", "CREATE INDEX a ON customer (full_name)")]
)
class Customer:
    name = String(max_length=50, referenced_as="full_name")

# isort: skip_file
from protean import Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)")],
)
class Customer:
    name = String(referenced_as="full_name")
    email = String(max_length=50)

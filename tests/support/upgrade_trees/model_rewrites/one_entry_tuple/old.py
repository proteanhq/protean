# isort: skip_file
# fmt: off
from protean import Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=(Index("name"), Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)"))
)
class Customer:
    name = String(max_length=20)
    email = String(max_length=20)


@d.aggregate(
    indexes=(Index.from_sql("sqlite", "CREATE INDEX b ON supplier (email)"), Index("name"))
)
class Supplier:
    name = String(max_length=20)
    email = String(max_length=20)

# fmt: off
from protean import Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=[
        Index("email"),
        Index.from_sql("postgresql", "CREATE INDEX email_idx ON customer (email)"),
    ]
)
class Customer:
    email = String(max_length=50)

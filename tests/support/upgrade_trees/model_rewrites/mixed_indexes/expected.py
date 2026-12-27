# fmt: off
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate, indexes=[
        Index("email"),
    ]):
    email: str | None = field(max_length=50, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[
        Index.from_sql("postgresql", "CREATE INDEX email_idx ON customer (email)"),
    ],
):
    pass

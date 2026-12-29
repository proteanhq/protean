# isort: skip_file
# fmt: off
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate, indexes=(Index("name"),)):
    name: str | None = field(max_length=20, default=None)
    email: str | None = field(max_length=20, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)")],
):
    pass


class Supplier(Aggregate, indexes=(Index("name"),)):
    name: str | None = field(max_length=20, default=None)
    email: str | None = field(max_length=20, default=None)


class SupplierModel(
    DatabaseModel,
    part_of=Supplier,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX b ON supplier (email)")],
):
    pass

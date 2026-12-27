# isort: skip_file
from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import field


class Address(ValueObject):
    city: str | None = field(max_length=40, default=None)


class Supplier(Aggregate):
    name: str | None = field(max_length=50, default=None)
    shipping_address: Address | None = None


class SupplierMemoryModel(DatabaseModel, part_of=Supplier, database_type="memory"):
    shipping_address_city = "locality"

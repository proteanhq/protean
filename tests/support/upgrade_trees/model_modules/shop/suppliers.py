# isort: skip_file
from protean.fields import ValueObject
from shop.addresses import Address
from shop.domain import shop


@shop.aggregate
class Supplier:
    shipping_address = ValueObject(Address)

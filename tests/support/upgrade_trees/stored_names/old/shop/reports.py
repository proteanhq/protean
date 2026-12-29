# isort: skip_file
from protean.fields import Identifier, String, ValueObject
from shop.addresses import Address
from shop.domain import shop


@shop.projection
class CustomerReport:
    report_id = Identifier(identifier=True)
    title = String(max_length=50, referenced_as="heading")
    address = ValueObject(Address)

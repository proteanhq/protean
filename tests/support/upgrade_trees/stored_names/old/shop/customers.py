# isort: skip_file
from protean.fields import HasMany, Identifier, Reference, String, ValueObject
from shop.addresses import Address
from shop.domain import shop


@shop.aggregate
class Customer:
    customer_id = Identifier(identifier=True, referenced_as="customer_key")
    name = String(max_length=50, referenced_as="full_name")
    shipping_address = ValueObject(Address, referenced_as="ship_to")
    contacts = HasMany("Contact")


@shop.entity(part_of=Customer)
class Contact:
    phone = String(max_length=20, referenced_as="phone_number")
    customer = Reference(Customer)

from protean.fields import (
    Date,
    Dict,
    HasMany,
    HasOne,
    List,
    Reference,
    String,
    ValueObject,
)
from shop.customers import Customer
from shop.domain import shop


@shop.value_object
class Address:
    street = String(max_length=100)


@shop.entity(part_of="Order")
class OrderItem:
    order = Reference("Order")  # The parent.

    sku = String(max_length=20)


@shop.entity(part_of="Order")
class Note:
    text = String(max_length=200)


@shop.aggregate
class Order:
    address = ValueObject(Address)
    billing = ValueObject(Address, required=True, description="Where the bill goes")
    gift_to = ValueObject("Address")
    addresses = List(content_type=ValueObject(Address))
    others = List(ValueObject(Address))
    by_kind = Dict(value_type=ValueObject(Address))
    items = HasMany(OrderItem, referenced_as="lines", description="Order lines")
    note = HasOne(Note, referenced_as="the_note")
    shipment = HasOne("Shipment")
    returns: list["Return"] = HasMany("Return")
    buyer = Reference(Customer)
    payer = Reference(Customer, referenced_as="payer_ref", required=True)

    def bill(self, customer: Customer) -> None:
        self.payer_ref = customer.customer_code


@shop.entity(part_of=Order)
class Shipment:
    order = Reference(Order)
    parcels = HasMany("Parcel")


@shop.entity(part_of=Shipment)
class Parcel:
    weight = String(max_length=10)
    shipment = Reference(Shipment)


@shop.entity(part_of=Order)
class Return:
    returned_on = Date()

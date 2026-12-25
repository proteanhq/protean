import datetime

from protean import Aggregate, Entity, ValueObject
from protean.fields import field
from shop.customers import Customer


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)


class OrderItem(Entity, part_of="Order"):
    sku: str | None = field(max_length=20, default=None)


class Note(Entity, part_of="Order"):
    text: str | None = field(max_length=200, default=None)


class Order(Aggregate):
    address: Address | None = None
    billing: Address = field(description="Where the bill goes")
    gift_to: "Address | None" = None
    addresses: list[Address] = field(default_factory=list)
    others: list[Address] = field(default_factory=list)
    by_kind: dict[str, Address] = field(default_factory=dict)
    items: list[OrderItem] = field(description="Order lines", default_factory=list)
    note: Note | None = None
    shipment: "Shipment | None" = None
    returns: list["Return"] = field(default_factory=list)
    buyer_customer_code: str | None = None
    payer_ref: str

    def bill(self, customer: Customer) -> None:
        self.payer_ref = customer.customer_code


class Shipment(Entity, part_of=Order):
    parcels: list["Parcel"] = field(default_factory=list)


class Parcel(Entity, part_of=Shipment):
    weight: str | None = field(max_length=10, default=None)


class Return(Entity, part_of=Order):
    returned_on: datetime.date | None = None

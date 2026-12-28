from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import (
    Dict,
    HasMany,
    HasOne,
    Identifier,
    List,
    Reference,
    String,
)
from protean.fields import ValueObject as Embedded


class Address(ValueObject):
    city = String(max_length=20)
    area = String(max_length=20, referenced_as="town")


class Person(ValueObject):
    id = String(max_length=20)


class Customer(Entity, part_of="Order"):
    name = String(max_length=20, referenced_as="full_name")


class OrderItem(Entity, part_of="Order"):
    sku = String(max_length=20)
    order = Reference("Order")
    seller = Reference("Order", referenced_as="seller_ref")


class Order(Aggregate):
    name = String(max_length=20)
    shipping_address = Embedded(Address)
    customer = HasOne(Customer)
    items = HasMany(OrderItem)


class Depot(Aggregate):
    location = Embedded(Address)
    location_city = String(max_length=20)
    contact = Embedded(Person)
    payload = Embedded(Address)
    billing = Embedded(Address)

    @property
    def billing_city(self):
        return self.billing.city


class Visit(Aggregate):
    contact_id = Identifier()
    payload = Dict()
    rows = List()
    town_name = String(max_length=20, referenced_as="sku")


class PlaceOrder(Command, part_of=Order):
    address = Embedded(Address)


class OrderPlaced(Event, part_of=Order):
    code = String(max_length=20)


class FindOrder(Query, part_of="OrderList"):
    code = String(max_length=20)


class OrderList(Projection):
    code = String(max_length=20, identifier=True)


class Fulfilment(ProcessManager):
    code = String(max_length=20)

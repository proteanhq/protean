from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.fields import String


class Money(ValueObject):
    currency = String()


class Product(Aggregate):
    name = String()


class AddProduct(Command, part_of=Product):
    name = String()


class ProductAdded(Event, part_of=Product):
    name = String()


class Part(Entity, part_of=Product):
    name = String()


class Priced:
    currency = "EUR"


class Gone(Aggregate):
    name = String()

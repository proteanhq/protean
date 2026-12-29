from protean import Aggregate, Command, Entity, Event, ValueObject


class Money(ValueObject):
    currency: str | None = None


class Product(Aggregate):
    name: str | None = None


class AddProduct(Command, part_of=Product):
    name: str | None = None


class ProductAdded(Event, part_of=Product):
    name: str | None = None


class Part(Entity, part_of=Product):
    name: str | None = None


class Priced:
    currency = "EUR"


class Gone(Aggregate):
    name: str | None = None

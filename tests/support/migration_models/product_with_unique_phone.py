from protean import Aggregate, ValueObject
from protean.fields import field


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    phone: Phone | None = field(unique=True, default=None)

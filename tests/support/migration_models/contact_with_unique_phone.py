from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Contacts")


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class Contact(Aggregate):
    phone: Phone | None = field(unique=True, default=None)

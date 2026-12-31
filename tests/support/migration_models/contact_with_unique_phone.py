from protean import Domain
from protean.fields import field

domain = Domain(name="Contacts")


@domain.value_object
class Phone:
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


@domain.aggregate
class Contact:
    phone: Phone | None = field(unique=True, default=None)

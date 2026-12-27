# isort: skip_file
from protean import ValueObject
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=80, default=None)
    city: str | None = field(max_length=40, default=None)

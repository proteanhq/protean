from protean import ValueObject
from protean.fields import String


class Address(ValueObject):
    city = String(referenced_as="town")

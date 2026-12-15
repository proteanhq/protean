from protean import ValueObject
from protean.fields import Float


class Money(ValueObject):
    amount = Float()

from protean.core.value_object import BaseValueObject
from protean.fields import Float


class Money(BaseValueObject):
    amount = Float()

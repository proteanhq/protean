# --8<-- [start:money]
from protean import Domain, ValueObject
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="ThinHandlersMoney")


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValidationError({"currency": ["Cannot add different currencies"]})
        return Money(amount=self.amount + other.amount, currency=self.currency)


# --8<-- [end:money]

domain.init()

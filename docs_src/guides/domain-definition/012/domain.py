# --8<-- [start:full]
import decimal

from protean import Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)

    @invariant.post
    def check_balance_is_positive_if_currency_is_USD(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})


# --8<-- [end:full]

domain.init()

from decimal import Decimal as D

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain(name="Banking")


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: D = field(precision=19, scale=4)


# --8<-- [start:replace]
from decimal import Decimal as D

balance = Balance(currency="USD", amount=D("100.00"))
updated = balance.replace(amount=D("200.00"))

assert updated.amount == D("200.00")
assert updated.currency == "USD"  # unchanged fields are preserved
assert balance.amount == D("100.00")  # original is not modified
# --8<-- [end:replace]

domain.init()

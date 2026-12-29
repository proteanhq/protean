from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Banking")


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: D = field(precision=19, scale=4, min_value=0)


class Account(Aggregate):
    balance: Balance | None = None
    name: str | None = field(max_length=30, default=None)


domain.init()


# --8<-- [start:dict]
from decimal import Decimal as D

with domain.domain_context():
    account = Account.from_dict(
        {
            "balance": {"currency": "USD", "amount": D("100.00")},
            "name": "Checking",
        }
    )
    assert account.balance == Balance(currency="USD", amount=D("100.00"))
# --8<-- [end:dict]

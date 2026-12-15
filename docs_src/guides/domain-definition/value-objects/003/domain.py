from protean import Aggregate, Domain, ValueObject
from protean.fields import Decimal, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Banking")


class Balance(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class Account(Aggregate):
    balance = ValueObjectField(Balance)
    name: String(max_length=30)


domain.init()


# --8<-- [start:dict]
from decimal import Decimal as D

with domain.domain_context():
    account = Account(
        balance={"currency": "USD", "amount": D("100.00")},
        name="Checking",
    )
    # Protean converts the dict to a Balance value object
    assert account.balance == Balance(currency="USD", amount=D("100.00"))
# --8<-- [end:dict]

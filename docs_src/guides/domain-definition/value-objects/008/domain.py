from decimal import Decimal as D

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain(name="Pricing")


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: D = field(precision=19, scale=4)


class Email(ValueObject):
    address: str = field(max_length=254)


# --8<-- [start:hash]
prices: dict[Balance, str] = {}
prices[Balance(currency="USD", amount=D("9.99"))] = "budget"
prices[Balance(currency="USD", amount=D("99.99"))] = "premium"

unique_emails: set[Email] = set()
unique_emails.add(Email(address="a@b.com"))
unique_emails.add(Email(address="c@d.com"))
# --8<-- [end:hash]

domain.init()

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
prices = {
    Balance(currency="USD", amount=D("9.99")): "budget",  # pyright: ignore[reportUnhashable]
    Balance(currency="USD", amount=D("99.99")): "premium",  # pyright: ignore[reportUnhashable]
}

unique_emails = {Email(address="a@b.com"), Email(address="c@d.com")}  # pyright: ignore[reportUnhashable]
# --8<-- [end:hash]

domain.init()

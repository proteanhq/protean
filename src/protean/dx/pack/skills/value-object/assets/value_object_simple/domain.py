"""Define a Balance value object and embed it in an Account aggregate.

Usage:
    python value_object_simple/domain.py
"""

from decimal import Decimal

from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    """An amount of money held in one currency."""

    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4, min_value=0)


class Account(Aggregate):
    """A customer's account at the bank."""

    balance: Balance
    name: str = field(max_length=50)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        bal1 = Balance(currency="USD", amount=Decimal("100.00"))
        print(f"Balance 1: {bal1.currency} {bal1.amount}")

        bal2 = Balance(currency="USD", amount=Decimal("100.00"))
        print(f"Balance 2: {bal2.currency} {bal2.amount}")

        print(f"bal1 == bal2: {bal1 == bal2}")

        bal3 = Balance(currency="EUR", amount=Decimal("100.00"))
        print(f"bal1 == bal3: {bal1 == bal3}")

        account = Account(
            balance=Balance(currency="USD", amount=Decimal("500.00")), name="Checking"
        )
        print(
            f"\nAccount: {account.name}, Balance: {account.balance.currency} {account.balance.amount}"
        )

        try:
            bal1.currency = "EUR"
        except Exception as e:
            print(f"\nImmutability enforced: {e}")

        account.balance = Balance(currency="USD", amount=Decimal("600.00"))
        print(f"\nUpdated account balance: {account.balance.amount}")

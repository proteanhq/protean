"""Define a Balance value object and embed it in an Account aggregate.

Usage:
    python value_object_simple/domain.py
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject
from protean.fields import Decimal, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Balance(ValueObject):
    """An amount of money held in one currency."""

    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class Account(Aggregate):
    """A customer's account at the bank."""

    balance = ValueObjectField(Balance, required=True)
    name: String(max_length=50, required=True)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        bal1 = Balance(currency="USD", amount=D("100.00"))
        print(f"Balance 1: {bal1.currency} {bal1.amount}")

        bal2 = Balance(currency="USD", amount=D("100.00"))
        print(f"Balance 2: {bal2.currency} {bal2.amount}")

        print(f"bal1 == bal2: {bal1 == bal2}")

        bal3 = Balance(currency="EUR", amount=D("100.00"))
        print(f"bal1 == bal3: {bal1 == bal3}")

        account = Account(
            balance=Balance(currency="USD", amount=D("500.00")), name="Checking"
        )
        print(
            f"\nAccount: {account.name}, Balance: {account.balance.currency} {account.balance.amount}"
        )

        account2 = Account(
            balance_currency="EUR", balance_amount=D("1000.00"), name="Savings"
        )
        print(
            f"Account 2: {account2.name}, Balance: {account2.balance.currency} {account2.balance.amount}"
        )

        try:
            bal1.currency = "EUR"
        except Exception as e:
            print(f"\nImmutability enforced: {e}")

        account.balance = Balance(currency="USD", amount=D("600.00"))
        print(f"\nUpdated account balance: {account.balance.amount}")

"""Rebuild an event-sourced BankAccount from events upcast to their current version.

Usage:
    from upcaster_with_es_aggregate import domain, BankAccount

    domain.init(traverse=False)
    with domain.domain_context():
        account = BankAccount.open(
            account_id="ACCT-1", owner="Alice", initial_balance=100.0, currency="USD"
        )
        account.deposit(D("50.00"))
"""

from decimal import Decimal as D

from protean import Domain
from protean.core.aggregate import apply
from protean.core.upcaster import BaseUpcaster
from protean.fields import Decimal, Identifier, String

domain = Domain()


@domain.event(part_of="BankAccount")
class AccountOpened:
    """Raised when a bank account is opened."""

    __version__ = 2

    account_id = Identifier(required=True)
    owner = String(required=True, max_length=150)
    initial_balance = Decimal(precision=19, scale=4, required=True)
    currency = String(required=True)


@domain.event(part_of="BankAccount")
class FundsDeposited:
    """Raised when money is paid into an account."""

    account_id = Identifier(required=True)
    amount = Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="BankAccount")
class FundsWithdrawn:
    """Raised when money is taken out of an account."""

    account_id = Identifier(required=True)
    amount = Decimal(precision=19, scale=4, required=True)


@domain.upcaster(event_type=AccountOpened, from_version=1, to_version=2)
class UpcastAccountOpenedV1ToV2(BaseUpcaster):
    """Treats each account opened before v2 as an account in USD."""

    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


@domain.aggregate(event_sourced=True)
class BankAccount:
    """A customer's bank account."""

    account_id = Identifier(identifier=True)
    owner = String(required=True, max_length=150)
    balance = Decimal(precision=19, scale=4, default=0)
    currency = String(default="USD")

    @classmethod
    def open(cls, account_id, owner, initial_balance=D("0.00"), currency="USD"):
        account = cls(
            account_id=account_id,
            owner=owner,
            balance=initial_balance,
            currency=currency,
        )
        account.raise_(
            AccountOpened(
                account_id=account_id,
                owner=owner,
                initial_balance=initial_balance,
                currency=currency,
            )
        )
        return account

    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.raise_(FundsDeposited(account_id=self.account_id, amount=amount))

    def withdraw(self, amount):
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > self.balance:
            raise ValueError("Insufficient funds")
        self.raise_(FundsWithdrawn(account_id=self.account_id, amount=amount))

    @apply
    def on_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner = event.owner
        self.balance = event.initial_balance
        self.currency = event.currency

    @apply
    def on_deposited(self, event: FundsDeposited):
        self.balance += event.amount

    @apply
    def on_withdrawn(self, event: FundsWithdrawn):
        self.balance -= event.amount


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        account = BankAccount.open(
            account_id="ACCT-1",
            owner="Alice",
            initial_balance=1000.0,
            currency="EUR",
        )
        print(
            f"Opened: {account.owner}, balance={account.balance}, currency={account.currency}"
        )

        account.deposit(D("250.00"))
        print(f"After deposit: balance={account.balance}")

        account.withdraw(D("100.00"))
        print(f"After withdrawal: balance={account.balance}")

        reconstructed = BankAccount.from_events(account._events)
        print(
            f"\nReconstructed: balance={reconstructed.balance}, currency={reconstructed.currency}"
        )

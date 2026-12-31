"""An event-sourced account, copied into a generated project's package.

The domain registers these classes from their folder when it initializes, so
the module names no domain.
"""

from protean import Aggregate, Event, apply


class AccountOpened(Event, part_of="Account"):
    account_id: str


class Deposited(Event, part_of="Account"):
    amount: float


class Account(Aggregate, event_sourced=True):
    balance: float = 0.0

    @classmethod
    def open(cls, account_id: str) -> "Account":
        account = cls(id=account_id)
        account.raise_(AccountOpened(account_id=account_id))
        return account

    def deposit(self, amount: float) -> None:
        self.raise_(Deposited(amount=amount))

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.id = event.account_id

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount

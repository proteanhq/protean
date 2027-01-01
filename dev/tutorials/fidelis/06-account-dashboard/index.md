# Chapter 6: The Account Dashboard

The product team needs a customer-facing dashboard showing account summaries, current balance, transaction count, last activity. Reading this from the event store by replaying events every time is not practical. Now we build a **projection** (a denormalized, read-optimized view) and a **projector** that keeps it up to date automatically as events occur.

## The Write Model vs. Read Model

Our `Account` aggregate is the **write model**. It enforces business rules and records events. But querying it requires replaying events from the event store, which gets expensive as the history grows.

A **projection** is a **read model**: a flat, query-optimized table designed for a specific view. The projector listens to events and updates the projection automatically.

## Defining the Projection

```
# fragment
class AccountSummary(Projection):
    """A read-optimized view of account data for the dashboard."""

    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    transaction_count: int = 0
    last_transaction_at: datetime.datetime | None = None
```

Notice:

- Projections cannot hold child entities. This one uses basic field types only, so it maps to a flat database table.
- **`identifier=True`** marks the projection's primary key.
- The projection stores exactly the data the dashboard needs.

## Defining the Projector

```
# fragment
class AccountSummaryProjector(
    Projector,
    projector_for=AccountSummary,
    aggregates=[Account],
):
    """Maintains the AccountSummary projection from Account events."""

    @on(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        summary = AccountSummary(
            account_id=event.account_id,
            account_number=event.account_number,
            holder_name=event.holder_name,
            balance=event.opening_deposit,
            transaction_count=1,
            last_transaction_at=event._metadata.headers.time,
        )
        current_domain.repository_for(AccountSummary).add(summary)

    @on(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance += event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)

    @on(WithdrawalMade)
    def on_withdrawal_made(self, event: WithdrawalMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance -= event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)
```

Key concepts:

- **`projector_for=AccountSummary`** links this projector to its projection.
- **`aggregates=[Account]`** tells the projector which event streams to subscribe to.
- **`@on(EventType)`** maps each event to a handler method, an alias for `@handle` that reads better in projector context.
- Each handler loads, updates, and saves the projection through a repository.

Projections are Mutable

Unlike events (which are immutable facts), projections are mutable views. The projector loads, modifies, and saves them on every event, always overwriting with the latest derived state.

## Trying It Out

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        # Open an account with $1000
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        assert account_id is not None
        print(f"Account opened: {account_id}")

        # Make a deposit
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
            )
        )
        print("Deposit of $500.00 made")

        # Check the projection via the read-only view
        summary = current_domain.view_for(AccountSummary).get(account_id)
        print("\n=== Account Dashboard ===")
        print(f"Account: {summary.account_number}")
        print(f"Holder: {summary.holder_name}")
        print(f"Balance: ${summary.balance:.2f}")
        print(f"Transactions: {summary.transaction_count}")
        print(f"Last activity: {summary.last_transaction_at}")

        assert summary.balance == 1500.00
        assert summary.transaction_count == 2
        print("\nAll checks passed!")
```

```
$ python fidelis.py
Account opened: 42cf9ccb-246e-47d4-bf23-ac3791897cce
Deposit of $500.00 made

=== Account Dashboard ===
Account: ACC-001
Holder: Alice Johnson
Balance: $1500.00
Transactions: 2
Last activity: 2026-12-22 03:47:38.816774+00:00

All checks passed!
```

The opening deposit and the $500 deposit count as two transactions.

The projection was updated automatically by the projector as events flowed through the system.

## What We Built

- An **AccountSummary** projection. A flat, query-optimized read model.
- An **AccountSummaryProjector** that listens to account events and updates the projection.
- The **`@on` decorator** for mapping events to projector handlers.
- **`domain.view_for()`**: The read-only view API for querying projections (with `get()`, `query`, `find_by()`, `count()`, `exists()`).
- A clear separation between the **write model** (aggregate) and **read model** (projection).

In the next chapter, we will add event handlers for side effects like compliance alerts and notifications. Reactions that do not update a projection but trigger external actions.

## Full Source

fidelis.py after chapter 6

```
import datetime

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    Projection,
    Projector,
    apply,
    handle,
    invariant,
)
from protean.core.projector import on
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float


class DepositMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None


class WithdrawalMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None


class AccountClosed(Event, part_of="Account"):
    account_id: AccountId
    reason: str | None = None


class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError(
                {"balance": ["Insufficient funds: balance cannot be negative"]}
            )

    @invariant.post
    def closed_account_must_have_zero_balance(self):
        if self.status == "CLOSED" and self.balance != 0:
            raise ValidationError(
                {"status": ["Cannot close account with non-zero balance"]}
            )

    @classmethod
    def open(cls, account_number: str, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.account_id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    def deposit(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        self.raise_(
            DepositMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
            )
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
            )
        )

    def close(self, reason: str | None = None) -> None:
        self.raise_(
            AccountClosed(
                account_id=str(self.account_id),
                reason=reason,
            )
        )

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.account_number = event.account_number
        self.holder_name = event.holder_name
        self.balance = event.opening_deposit
        self.status = "ACTIVE"

    @apply
    def on_deposit_made(self, event: DepositMade):
        self.balance += event.amount

    @apply
    def on_withdrawal_made(self, event: WithdrawalMade):
        self.balance -= event.amount

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


class OpenAccount(Command, part_of=Account):
    account_number: str
    holder_name: str
    opening_deposit: float


class MakeDeposit(Command, part_of=Account):
    account_id: AccountId
    amount: float
    reference: str | None = None


class MakeWithdrawal(Command, part_of=Account):
    account_id: AccountId
    amount: float
    reference: str | None = None


class CloseAccount(Command, part_of=Account):
    account_id: AccountId
    reason: str | None = None


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_number=command.account_number,
            holder_name=command.holder_name,
            opening_deposit=command.opening_deposit,
        )
        current_domain.repository_for(Account).add(account)
        return str(account.account_id)

    @handle(MakeDeposit)
    def handle_make_deposit(self, command: MakeDeposit):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount, reference=command.reference)
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount, reference=command.reference)
        repo.add(account)

    @handle(CloseAccount)
    def handle_close_account(self, command: CloseAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.close(reason=command.reason)
        repo.add(account)


class AccountSummary(Projection):
    """A read-optimized view of account data for the dashboard."""

    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    transaction_count: int = 0
    last_transaction_at: datetime.datetime | None = None


class AccountSummaryProjector(
    Projector,
    projector_for=AccountSummary,
    aggregates=[Account],
):
    """Maintains the AccountSummary projection from Account events."""

    @on(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        summary = AccountSummary(
            account_id=event.account_id,
            account_number=event.account_number,
            holder_name=event.holder_name,
            balance=event.opening_deposit,
            transaction_count=1,
            last_transaction_at=event._metadata.headers.time,
        )
        current_domain.repository_for(AccountSummary).add(summary)

    @on(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance += event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)

    @on(WithdrawalMade)
    def on_withdrawal_made(self, event: WithdrawalMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance -= event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)


domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"
domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Open an account with $1000
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        assert account_id is not None
        print(f"Account opened: {account_id}")

        # Make a deposit
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
            )
        )
        print("Deposit of $500.00 made")

        # Check the projection via the read-only view
        summary = current_domain.view_for(AccountSummary).get(account_id)
        print("\n=== Account Dashboard ===")
        print(f"Account: {summary.account_number}")
        print(f"Holder: {summary.holder_name}")
        print(f"Balance: ${summary.balance:.2f}")
        print(f"Transactions: {summary.transaction_count}")
        print(f"Last activity: {summary.last_transaction_at}")

        assert summary.balance == 1500.00
        assert summary.transaction_count == 2
        print("\nAll checks passed!")
```

## Next

[Chapter 7: Reacting to Events →](https://docs.proteanhq.com/dev/tutorials/fidelis/07-reacting-to-events/index.md)

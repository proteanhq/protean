# --8<-- [start:full]
"""Chapter 13: Temporal Queries

Demonstrates how to load an event-sourced aggregate at a specific point
in time or at a specific version.  Temporal aggregates are read-only —
they represent a historical snapshot and cannot raise new events.
"""

from datetime import UTC, datetime
from typing import cast

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventSourcedRepository,
    apply,
    handle,
    invariant,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


# --8<-- [start:events]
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


# --8<-- [end:events]
# --8<-- [start:aggregate]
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


# --8<-- [end:aggregate]
# --8<-- [start:commands]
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


# --8<-- [end:commands]
# --8<-- [start:command_handler]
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


# --8<-- [end:command_handler]
domain.config["logging"]["level"] = "WARNING"
domain.init()


# --8<-- [start:at_version]
def account_at_version(account_id: str, version: int) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    # What was the state after the given event?
    account = repo.get(account_id, at_version=version)
    print(f"Balance at version {version}: ${account.balance:.2f}")
    return account


# --8<-- [end:at_version]
# --8<-- [start:as_of]
def account_as_of(account_id: str, moment: datetime) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    account = repo.get(account_id, as_of=moment)
    print(f"Balance on {moment:%B %d}: ${account.balance:.2f}")
    return account


# --8<-- [end:as_of]
# --8<-- [start:read_only]
def try_to_change(account: Account) -> str:
    try:
        account.raise_(
            DepositMade(
                account_id=str(account.account_id), amount=100.00, reference="late"
            )
        )
    except IncorrectUsageError as e:
        # "Cannot raise events on a temporally-loaded aggregate..."
        print(e.args[0])
        return e.args[0]
    return ""


# --8<-- [end:read_only]
# --8<-- [start:temporal_usage]
if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Build up a transaction history
        # Event 0: AccountOpened  -> balance $1000
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        assert account_id is not None
        print(f"Account opened: {account_id}")

        # Event 1: DepositMade   -> balance $1500
        domain.process(
            MakeDeposit(account_id=account_id, amount=500.00, reference="paycheck")
        )

        # Event 2: DepositMade   -> balance $1700
        domain.process(
            MakeDeposit(account_id=account_id, amount=200.00, reference="refund")
        )

        # Capture a timestamp between events for as_of queries
        midpoint = datetime.now(UTC)

        # Event 3: WithdrawalMade -> balance $1200
        domain.process(
            MakeWithdrawal(account_id=account_id, amount=500.00, reference="rent")
        )

        # Event 4: DepositMade    -> balance $1500
        domain.process(
            MakeDeposit(account_id=account_id, amount=300.00, reference="freelance")
        )

        repo = current_domain.repository_for(Account)

        # --- Current state ---
        current = repo.get(account_id)
        print(f"\nCurrent balance: ${current.balance:.2f} (version {current._version})")
        assert current.balance == 1500.00

        # --- Temporal query: at_version ---
        # at_version=2 replays events 0, 1, and 2 (the first 3 events)
        historical = account_at_version(account_id, 2)
        assert historical.balance == 1700.00  # 1000 + 500 + 200

        # --- Temporal query: as_of ---
        # Load the aggregate as it was at the midpoint timestamp
        snapshot_in_time = account_as_of(account_id, midpoint)
        assert snapshot_in_time.balance == 1700.00  # Before rent withdrawal

        # --- Temporal aggregates are read-only ---
        message = try_to_change(historical)
        assert message.startswith("Cannot raise events")

        print("\nAll checks passed!")
# --8<-- [end:temporal_usage]
# --8<-- [end:full]

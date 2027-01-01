# --8<-- [start:full]
"""Chapter 15: Fact Events

Demonstrates how fact events provide a snapshot of aggregate state after every
change.  Fact events are auto-generated when an aggregate is configured with
``fact_events=True``.  They flow through a separate ``<aggregate>-fact``
stream, making them ideal for building projections that only need the latest
state rather than reconstructing it from individual domain events.
"""

import datetime

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


# --8<-- [start:aggregate_with_facts]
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


# --8<-- [start:fact_events_aggregate]
class Account(Aggregate, event_sourced=True, fact_events=True):
    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")
    # --8<-- [end:fact_events_aggregate]

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError(
                {"balance": ["Insufficient funds: balance cannot be negative"]}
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


# --8<-- [end:aggregate_with_facts]
# --8<-- [start:report_projection]
class AccountReport(Projection):
    """A projection built entirely from fact events.

    Each fact event carries the full aggregate state, so the handler
    overwrites the projection record, with no incremental calculations.
    """

    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")
    last_updated: datetime.datetime | None = None


# --8<-- [end:report_projection]
# --8<-- [start:report_projector]
class AccountReportHandler(EventHandler, part_of=Account):
    """Maintains the AccountReport projection from Account fact events.

    Each fact event carries the complete aggregate state, so the handler
    creates the record or overwrites it.

    Protean generates the fact event class, so ``@handle`` names it by its
    type string.
    """

    @handle("Fidelis.AccountFactEvent.v1")
    def on_account_fact_event(self, event):
        repo = current_domain.repository_for(AccountReport)

        report = repo.get_or_none(event.account_id)
        if report is None:
            report = AccountReport(
                account_id=event.account_id,
                account_number=event.account_number,
                holder_name=event.holder_name,
                balance=event.balance,
                status=event.status,
            )
        else:
            report.account_number = event.account_number
            report.holder_name = event.holder_name
            report.balance = event.balance
            report.status = event.status

        repo.add(report)


# --8<-- [end:report_projector]
domain.config["logging"]["level"] = "WARNING"
domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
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

        # Make a withdrawal
        domain.process(
            MakeWithdrawal(
                account_id=account_id,
                amount=200.00,
                reference="groceries",
            )
        )
        print("Withdrawal of $200.00 made")

        # Verify account state from the event-sourced aggregate
        repo = current_domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nAggregate balance: ${account.balance:.2f}")
        assert account.balance == 1300.00  # 1000 + 500 - 200

        # Verify fact events were generated in the event store
        fact_stream = f"{Account.meta_.stream_category}-fact-{account_id}"
        fact_messages = list(domain.event_store.read_all(fact_stream))
        print(f"\nFact events in stream: {len(fact_messages)}")
        for msg in fact_messages:
            state = msg.data
            print(f"  Balance: ${state['balance']:.2f}, Status: {state['status']}")

        assert len(fact_messages) == 3  # One per state change
        # Last fact event has the final state
        last_fact = fact_messages[-1].data
        assert last_fact["balance"] == 1300.00
        assert last_fact["status"] == "ACTIVE"

        # AccountReportHandler copied each fact event to the projection
        report = current_domain.view_for(AccountReport).get(account_id)
        print(f"\nReport balance: ${report.balance:.2f}, Status: {report.status}")
        assert report.balance == 1300.00
        assert report.status == "ACTIVE"

        print("\nAll checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]

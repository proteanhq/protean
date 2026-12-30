# --8<-- [start:full]
"""Chapter 17: Dead Letter Queues

``ComplianceAlertHandler`` fails on a deposit that has no reference. When the
server runs it, the stream subscription retries the deposit and then moves it
to the dead letter queue (DLQ). The ``protean dlq`` commands list, inspect,
replay and purge the messages in the DLQ:

    protean dlq list --domain=fidelis
    protean dlq inspect <dlq-id> --domain=fidelis
    protean dlq replay <dlq-id> --domain=fidelis
    protean dlq purge --subscription=fidelis::account --domain=fidelis
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

# --8<-- [start:domain_setup]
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


# --8<-- [end:domain_setup]
# --8<-- [start:compliance_handler]
class ComplianceAlertHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_large_deposit(self, event: DepositMade):
        # The bug: ``reference`` is None on a deposit made without one.
        if event.reference.startswith("WIRE-") and event.amount >= 10000:
            print(f"  [COMPLIANCE] Large wire: ${event.amount:.2f}")


# --8<-- [end:compliance_handler]
domain.config["logging"]["level"] = "WARNING"
domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # Handle the commands now, so the account exists before the deposit.
        # The server handles the events.
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-7742",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            ),
            asynchronous=False,
        )
        print(f"Account opened: {account_id}")

        # Neither deposit carries a reference
        for amount in (12000.00, 15000.00):
            domain.process(
                MakeDeposit(account_id=account_id, amount=amount),
                asynchronous=False,
            )
            print(f"Deposit of ${amount:.2f} made")
# --8<-- [end:usage]
# --8<-- [end:full]

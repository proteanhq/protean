# --8<-- [start:full]
"""Chapter 19: Priority Lanes

Demonstrates how to use priority lanes to separate production traffic from
bulk/migration operations.  When priority lanes are enabled in the server
configuration, events tagged with low priority are routed to a separate
"backfill" Redis Stream and processed only when the primary stream is empty.

The ``processing_priority`` context manager tags all commands processed within
its scope with the specified priority level.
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
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

# --8<-- [start:priority_enum]
from protean.utils.processing import Priority, processing_priority

# Priority.BULK     = -100
# Priority.LOW      = -50
# Priority.NORMAL   =  0   (default)
# Priority.HIGH     =  50
# Priority.CRITICAL =  100
# --8<-- [end:priority_enum]

# --8<-- [start:domain_setup]
domain = Domain(name="fidelis")


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class Account(Aggregate, event_sourced=True):
    account_number: String(max_length=20, required=True)
    holder_name: String(max_length=100, required=True)
    balance: Float(default=0.0)
    status: String(max_length=20, default="ACTIVE")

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
                account_id=str(account.id),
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
                account_id=str(self.id),
                amount=amount,
                reference=reference,
            )
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
            )
        )

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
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
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_number=command.account_number,
            holder_name=command.holder_name,
            opening_deposit=command.opening_deposit,
        )
        current_domain.repository_for(Account).add(account)
        return str(account.id)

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


class NotificationHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        print(f"  [NOTIFY] Deposit of ${event.amount:.2f} ({event.reference})")


# --8<-- [end:domain_setup]
# --8<-- [start:sync_commands]
# Commands run inline, so domain.process() returns after the handler.
# Events go through the outbox to the server, which reads them by lane.
domain.config["command_processing"] = "sync"
# --8<-- [end:sync_commands]
domain.config["logging"]["level"] = "WARNING"
domain.init()


# --8<-- [start:migrate_legacy_accounts]
def migrate_legacy_accounts(legacy_accounts: list[dict]) -> None:
    with processing_priority(Priority.BULK):
        for i, legacy in enumerate(legacy_accounts):
            domain.process(
                OpenAccount(
                    account_number=legacy["number"],
                    holder_name=legacy["name"],
                    opening_deposit=legacy["balance"],
                )
            )
            if i % 10_000 == 0:
                print(f"Migrated {i:,} accounts...")

    print(f"Migration complete: {len(legacy_accounts):,} accounts queued.")


# --8<-- [end:migrate_legacy_accounts]
# --8<-- [start:nested_priorities]
def migrate_around_a_vip_deposit(vip_account_id: str) -> None:
    with processing_priority(Priority.BULK):
        # These go to backfill stream
        domain.process(
            OpenAccount(
                account_number="MIGR-001",
                holder_name="Ada Lovelace",
                opening_deposit=100.0,
            )
        )

        # But a critical real-time deposit still goes to primary
        with processing_priority(Priority.CRITICAL):
            domain.process(MakeDeposit(account_id=vip_account_id, amount=1_000_000))

        # Back to BULK for remaining migration
        domain.process(
            OpenAccount(
                account_number="MIGR-002",
                holder_name="Alan Turing",
                opening_deposit=250.0,
            )
        )


# --8<-- [end:nested_priorities]
# --8<-- [start:per_command_priority]
def open_migrated_account() -> str:
    return domain.process(
        OpenAccount(
            account_number="MIGR-001", holder_name="Ada Lovelace", opening_deposit=100.0
        ),
        priority=Priority.BULK,
    )


# --8<-- [end:per_command_priority]
# --8<-- [start:migration_example]
if __name__ == "__main__":
    with domain.domain_context():
        # Normal production traffic — uses default NORMAL priority
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=5000.00,
            )
        )
        print(f"[NORMAL] Account opened: {account_id}")

        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=1000.00,
                reference="paycheck",
            )
        )
        print("[NORMAL] Deposit of $1,000.00 made")

        # Bulk migration — uses BULK priority so events are routed to the
        # backfill lane and processed only when the primary lane is empty
        migration_deposits = [
            {"amount": 100.00, "reference": "migration-batch-001"},
            {"amount": 200.00, "reference": "migration-batch-002"},
            {"amount": 150.00, "reference": "migration-batch-003"},
        ]

        with processing_priority(Priority.BULK):
            for item in migration_deposits:
                domain.process(
                    MakeDeposit(
                        account_id=account_id,
                        amount=item["amount"],
                        reference=item["reference"],
                    )
                )
                print(f"[BULK] Deposit of ${item['amount']:.2f} made")

        # Verify final balance
        repo = current_domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nFinal balance: ${account.balance:.2f}")

        # 5000 + 1000 + 100 + 200 + 150 = 6450
        assert account.balance == 6450.00
        print("\nAll checks passed!")
# --8<-- [end:migration_example]
# --8<-- [end:full]

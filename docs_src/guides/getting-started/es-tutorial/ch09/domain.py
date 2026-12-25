# --8<-- [start:full]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    ProcessManager,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


# --8<-- [start:account_events]
class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class WithdrawalDeclined(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class DepositDeclined(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class AccountClosed(Event, part_of="Account"):
    account_id: Identifier(required=True)
    reason: String()


# --8<-- [end:account_events]
# --8<-- [start:account_aggregate]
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
                account_id=str(account.id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    # --8<-- [start:declines]
    def deposit(
        self,
        amount: float,
        reference: str | None = None,
        transfer_id: str | None = None,
    ) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        if self.status == "CLOSED":
            if transfer_id is None:
                raise ValidationError({"status": ["Account is closed"]})
            self.raise_(
                DepositDeclined(
                    account_id=str(self.id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Account is closed",
                )
            )
            return
        self.raise_(
            DepositMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
            )
        )

    def withdraw(
        self,
        amount: float,
        reference: str | None = None,
        transfer_id: str | None = None,
    ) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        if transfer_id is not None and amount > self.balance:
            self.raise_(
                WithdrawalDeclined(
                    account_id=str(self.id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Insufficient funds",
                )
            )
            return
        self.raise_(
            WithdrawalMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
            )
        )

    # --8<-- [end:declines]
    def close(self, reason: str | None = None) -> None:
        self.raise_(AccountClosed(account_id=str(self.id), reason=reason))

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

    @apply
    def on_withdrawal_declined(self, event: WithdrawalDeclined):
        pass  # A declined withdrawal leaves the balance unchanged

    @apply
    def on_deposit_declined(self, event: DepositDeclined):
        pass  # A declined deposit leaves the balance unchanged

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


class OpenAccount(Command, part_of=Account):
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class CloseAccount(Command, part_of=Account):
    account_id: Identifier(required=True)
    reason: String()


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
        account.deposit(
            command.amount,
            reference=command.reference,
            transfer_id=command.transfer_id,
        )
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(
            command.amount,
            reference=command.reference,
            transfer_id=command.transfer_id,
        )
        repo.add(account)

    @handle(CloseAccount)
    def handle_close_account(self, command: CloseAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.close(reason=command.reason)
        repo.add(account)


# --8<-- [end:account_aggregate]
# --8<-- [start:transfer_events]
class TransferInitiated(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)
    source_account_id: String(required=True)
    destination_account_id: String(required=True)
    amount: Float(required=True)


class TransferCompleted(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)


class TransferFailed(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)
    reason: String(required=True)


# --8<-- [end:transfer_events]
# --8<-- [start:transfer_aggregate]
class Transfer(Aggregate, event_sourced=True):
    source_account_id: String(max_length=50, required=True)
    destination_account_id: String(max_length=50, required=True)
    amount: Float(required=True)
    status: String(max_length=20, default="INITIATED")

    @classmethod
    def initiate(
        cls,
        source_account_id: str,
        destination_account_id: str,
        amount: float,
    ):
        if amount <= 0:
            raise ValidationError({"amount": ["Transfer amount must be positive"]})
        transfer = cls._create_new()
        transfer.raise_(
            TransferInitiated(
                transfer_id=str(transfer.id),
                source_account_id=source_account_id,
                destination_account_id=destination_account_id,
                amount=amount,
            )
        )
        return transfer

    def complete(self) -> None:
        self.raise_(TransferCompleted(transfer_id=str(self.id)))

    def fail(self, reason: str) -> None:
        self.raise_(TransferFailed(transfer_id=str(self.id), reason=reason))

    @apply
    def on_transfer_initiated(self, event: TransferInitiated):
        self.id = event.transfer_id
        self.source_account_id = event.source_account_id
        self.destination_account_id = event.destination_account_id
        self.amount = event.amount
        self.status = "INITIATED"

    @apply
    def on_transfer_completed(self, event: TransferCompleted):
        self.status = "COMPLETED"

    @apply
    def on_transfer_failed(self, event: TransferFailed):
        self.status = "FAILED"


# --8<-- [end:transfer_aggregate]
# --8<-- [start:transfer_commands]
class InitiateTransfer(Command, part_of=Transfer):
    source_account_id: String(required=True)
    destination_account_id: String(required=True)
    amount: Float(required=True)


class CompleteTransfer(Command, part_of=Transfer):
    transfer_id: Identifier(required=True)


class FailTransfer(Command, part_of=Transfer):
    transfer_id: Identifier(required=True)
    reason: String(required=True)


# --8<-- [end:transfer_commands]
# --8<-- [start:transfer_handler]
class TransferCommandHandler(CommandHandler, part_of=Transfer):
    @handle(InitiateTransfer)
    def handle_initiate_transfer(self, command: InitiateTransfer):
        # A missing account raises ObjectNotFoundError before any account changes
        accounts = current_domain.repository_for(Account)
        accounts.get(command.source_account_id)
        accounts.get(command.destination_account_id)

        transfer = Transfer.initiate(
            source_account_id=command.source_account_id,
            destination_account_id=command.destination_account_id,
            amount=command.amount,
        )
        current_domain.repository_for(Transfer).add(transfer)
        return str(transfer.id)

    @handle(CompleteTransfer)
    def handle_complete_transfer(self, command: CompleteTransfer):
        repo = current_domain.repository_for(Transfer)
        transfer = repo.get(command.transfer_id)
        transfer.complete()
        repo.add(transfer)

    @handle(FailTransfer)
    def handle_fail_transfer(self, command: FailTransfer):
        repo = current_domain.repository_for(Transfer)
        transfer = repo.get(command.transfer_id)
        transfer.fail(reason=command.reason)
        repo.add(transfer)


# --8<-- [end:transfer_handler]
# --8<-- [start:process_manager]
class FundsTransferPM(
    ProcessManager,
    stream_categories=["fidelis::transfer", "fidelis::account"],
):
    transfer_id: Identifier()
    source_account_id: String()
    destination_account_id: String()
    amount: Float()
    status: String(default="new")

    @handle(TransferInitiated, start=True, correlate="transfer_id")
    def on_transfer_initiated(self, event: TransferInitiated) -> None:
        self.transfer_id = event.transfer_id
        self.source_account_id = event.source_account_id
        self.destination_account_id = event.destination_account_id
        self.amount = event.amount
        self.status = "withdrawing"

        current_domain.process(
            MakeWithdrawal(
                account_id=self.source_account_id,
                amount=self.amount,
                reference=f"transfer:{self.transfer_id}",
                transfer_id=self.transfer_id,
            )
        )

    @handle(WithdrawalMade, correlate="transfer_id")
    def on_withdrawal_made(self, event: WithdrawalMade) -> None:
        self.status = "depositing"

        current_domain.process(
            MakeDeposit(
                account_id=self.destination_account_id,
                amount=self.amount,
                reference=f"transfer:{self.transfer_id}",
                transfer_id=self.transfer_id,
            )
        )

    @handle(WithdrawalDeclined, correlate="transfer_id")
    def on_withdrawal_declined(self, event: WithdrawalDeclined) -> None:
        self.status = "failing"

        current_domain.process(
            FailTransfer(transfer_id=self.transfer_id, reason=event.reason)
        )

    @handle(DepositMade, correlate="transfer_id")
    def on_deposit_made(self, event: DepositMade) -> None:
        self.status = "completing"

        current_domain.process(CompleteTransfer(transfer_id=self.transfer_id))

    @handle(DepositDeclined, correlate="transfer_id")
    def on_deposit_declined(self, event: DepositDeclined) -> None:
        self.status = "reversing"

        current_domain.process(
            FailTransfer(transfer_id=self.transfer_id, reason=event.reason)
        )

    @handle(TransferCompleted, correlate="transfer_id")
    def on_transfer_completed(self, event: TransferCompleted) -> None:
        self.status = "completed"
        self.mark_as_complete()

    @handle(TransferFailed, correlate="transfer_id", end=True)
    def on_transfer_failed(self, event: TransferFailed) -> None:
        if self.status == "reversing":
            # Return the withdrawn amount to the source account. The deposit
            # carries no transfer_id, so this process manager ignores it.
            current_domain.process(
                MakeDeposit(
                    account_id=self.source_account_id,
                    amount=self.amount,
                    reference=f"reversal:{self.transfer_id}",
                )
            )
        self.status = "failed"


# --8<-- [end:process_manager]
domain.config["logging"]["level"] = "WARNING"
domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        alice_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=10000.00,
            )
        )
        bob_id = domain.process(
            OpenAccount(
                account_number="ACC-002",
                holder_name="Bob Smith",
                opening_deposit=5000.00,
            )
        )
        carol_id = domain.process(
            OpenAccount(
                account_number="ACC-003",
                holder_name="Carol Davis",
                opening_deposit=0.00,
            )
        )
        domain.process(CloseAccount(account_id=carol_id, reason="Moved abroad"))

        accounts = current_domain.repository_for(Account)
        transfers = current_domain.repository_for(Transfer)

        def transfer(destination_id: str, amount: float) -> str:
            transfer_id = domain.process(
                InitiateTransfer(
                    source_account_id=alice_id,
                    destination_account_id=destination_id,
                    amount=amount,
                )
            )
            status = transfers.get(transfer_id).status
            balance = accounts.get(alice_id).balance
            print(f"Transfer of ${amount:.2f}: {status}, Alice has ${balance:.2f}")
            return status

        # Bob's account accepts the deposit
        assert transfer(bob_id, 3000.00) == "COMPLETED"
        # Carol's closed account declines the deposit, so Alice gets $500 back
        assert transfer(carol_id, 500.00) == "FAILED"
        # Alice's account declines the withdrawal
        assert transfer(bob_id, 20000.00) == "FAILED"

        assert accounts.get(alice_id).balance == 7000.00
        assert accounts.get(bob_id).balance == 8000.00
        print("\nAll checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]

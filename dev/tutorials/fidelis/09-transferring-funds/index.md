# Chapter 9: Transferring Funds

The product team wants account-to-account transfers. This is not a single-aggregate operation. It involves debiting one account and crediting another. If the debit succeeds but the credit fails, we have inconsistent state.

Now we introduce a **process manager**, a stateful coordinator that orchestrates multi-step workflows across aggregates using events and commands.

## Why Not a Single Transaction?

In DDD, each aggregate is a transaction boundary. You cannot modify two aggregates in the same transaction. A funds transfer must:

1. Debit the source account
1. Credit the destination account
1. Return the debit to the source account if the destination declines the credit

A process manager coordinates these steps through events and commands, maintaining eventual consistency.

## Accounts That Decline a Transfer

The process manager has to learn when a step fails. A `ValidationError` cannot tell it. In synchronous processing, each command the process manager sends joins the process manager's own Unit of Work, and a failed command rolls back that whole Unit of Work (see [Nested Units of Work](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#nested-units-of-work)).

So the account records a refusal as an event. Each transfer command carries a `transfer_id`, and the account raises `WithdrawalDeclined` when the balance is too low, or `DepositDeclined` when the account is closed:

```
# fragment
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
                    account_id=str(self.account_id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Account is closed",
                )
            )
            return
        self.raise_(
            DepositMade(
                account_id=str(self.account_id),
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
                    account_id=str(self.account_id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Insufficient funds",
                )
            )
            return
        self.raise_(
            WithdrawalMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
            )
        )
```

When the account refuses a deposit or withdrawal that has no `transfer_id`, it still raises `ValidationError`. The full source below defines the two new events and an `@apply` handler for each, which leaves the balance unchanged. It also brings back `close()`, `CloseAccount` and the `closed_account_must_have_zero_balance` invariant from [Chapter 4](https://docs.proteanhq.com/dev/tutorials/fidelis/04-business-rules/index.md). The transfer handler loads the source and the destination account first, so an ID that names no account raises `ObjectNotFoundError`. `Transfer.initiate()` then rejects an amount that is not positive. Both checks run before any account changes.

The `transfer_id` on the account events also tells the process manager which transfer the event belongs to.

## The Transfer Aggregate

Next, we define a `Transfer` aggregate to represent the transfer itself:

```
# fragment
type TransferId = str


class TransferInitiated(Event, part_of="Transfer"):
    transfer_id: TransferId
    source_account_id: AccountId
    destination_account_id: AccountId
    amount: float


class TransferCompleted(Event, part_of="Transfer"):
    transfer_id: TransferId


class TransferFailed(Event, part_of="Transfer"):
    transfer_id: TransferId
    reason: str
```

```
# fragment
class Transfer(Aggregate, event_sourced=True):
    transfer_id: TransferId = auto(identifier=True)
    source_account_id: AccountId = field(max_length=50)
    destination_account_id: AccountId = field(max_length=50)
    amount: float
    status: str = field(max_length=20, default="INITIATED")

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
                transfer_id=str(transfer.transfer_id),
                source_account_id=source_account_id,
                destination_account_id=destination_account_id,
                amount=amount,
            )
        )
        return transfer

    def complete(self) -> None:
        self.raise_(TransferCompleted(transfer_id=str(self.transfer_id)))

    def fail(self, reason: str) -> None:
        self.raise_(TransferFailed(transfer_id=str(self.transfer_id), reason=reason))

    @apply
    def on_transfer_initiated(self, event: TransferInitiated):
        self.transfer_id = event.transfer_id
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
```

The transfer tracks its own lifecycle: INITIATED → COMPLETED or FAILED.

## The Process Manager

The `FundsTransferPM` process manager listens to events from both the Transfer and Account streams and coordinates the flow:

```
# fragment
class FundsTransferPM(
    ProcessManager,
    stream_categories=["fidelis::transfer", "fidelis::account"],
):
    transfer_id: TransferId
    source_account_id: AccountId
    destination_account_id: AccountId
    amount: float
    status: str = "new"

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
```

Key concepts:

- **`@handle(TransferInitiated, start=True, correlate="transfer_id")`**: `start=True` means "create a new PM instance when this event arrives." The `correlate` parameter maps the event to the PM instance.
- **`correlate="transfer_id"`** on the account events routes them to the correct PM instance based on the transfer ID. An account event with no `transfer_id`, such as a deposit at the counter, matches no instance, and the PM skips it.
- Each handler can issue commands via `current_domain.process()` to trigger work in other aggregates.
- **`mark_as_complete()`** and **`end=True`** end the process. No further events will be processed for this instance.

## The Flow

```
InitiateTransfer (command)
    └── TransferInitiated (event)
            └── PM: on_transfer_initiated()
                    └── MakeWithdrawal (command to source account)
                            └── WithdrawalMade (event)
                                    └── PM: on_withdrawal_made()
                                            └── MakeDeposit (command to dest)
                                                    └── DepositMade (event)
                                                            └── PM: on_deposit_made()
                                                                    └── CompleteTransfer
                                                                            └── TransferCompleted
                                                                                    └── PM: on_transfer_completed()
```

If the source account has too little money:

```
MakeWithdrawal (command)
    └── WithdrawalDeclined (event)
            └── PM: on_withdrawal_declined()
                    └── FailTransfer (command)
                            └── TransferFailed (event)
                                    └── PM: on_transfer_failed()
```

If the destination account is closed, the PM returns the money:

```
MakeDeposit (command to dest)
    └── DepositDeclined (event)
            └── PM: on_deposit_declined()
                    └── FailTransfer (command)
                            └── TransferFailed (event)
                                    └── PM: on_transfer_failed()
                                            └── MakeDeposit (command to source)
```

`on_transfer_failed()` sends the returning deposit only when the PM's status is `reversing`. Each handler changes one aggregate, so the failed transfer and the returned deposit commit in separate Units of Work.

## Running It

When it runs as a script, chapter 9's `fidelis.py` sets `event_processing` and `command_processing` to `sync`. Each `domain.process()` call then runs the whole flow, process manager included, before it returns. The script needs no server, and it can read the result at once.

Move chapter 8's `domain.toml` out of the folder first. Protean reads it from the script's folder, and its event store setting needs Message DB running:

```
mv domain.toml domain.toml.ch08
```

```
# fragment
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
        # process() returns None when Protean defers the command
        assert alice_id is not None
        assert bob_id is not None
        assert carol_id is not None
        domain.process(CloseAccount(account_id=carol_id, reason="Moved abroad"))

        accounts = current_domain.repository_for(Account)
        transfers = current_domain.repository_for(Transfer)

        def transfer(source_id: str, destination_id: str, amount: float) -> str:
            transfer_id = domain.process(
                InitiateTransfer(
                    source_account_id=source_id,
                    destination_account_id=destination_id,
                    amount=amount,
                )
            )
            status = transfers.get(transfer_id).status
            balance = accounts.get(alice_id).balance
            print(f"Transfer of ${amount:.2f}: {status}, Alice has ${balance:.2f}")
            return status

        # Bob's account accepts the deposit
        assert transfer(alice_id, bob_id, 3000.00) == "COMPLETED"
        # Carol's closed account declines the deposit, so Alice gets $500 back
        assert transfer(alice_id, carol_id, 500.00) == "FAILED"
        # Alice's account declines the withdrawal
        assert transfer(alice_id, bob_id, 20000.00) == "FAILED"

        assert accounts.get(alice_id).balance == 7000.00
        assert accounts.get(bob_id).balance == 8000.00
        print("\nAll checks passed!")
```

```
$ python fidelis.py
Transfer of $3000.00: COMPLETED, Alice has $7000.00
Transfer of $500.00: FAILED, Alice has $7000.00
Transfer of $20000.00: FAILED, Alice has $7000.00

All checks passed!
```

## Process Manager State

Process managers are themselves event-sourced. Their state changes are persisted as **transition events** in the event store. When the server restarts, PM instances are reconstituted from their transition events, just like aggregates.

## What We Built

- A **Transfer** aggregate with its own event stream.
- A **FundsTransferPM** process manager that coordinates the multi-step transfer workflow.
- **Cross-aggregate coordination** through events and commands.
- **`start=True`** and **`correlate=`** for PM lifecycle management.
- **`mark_as_complete()`** for process termination.
- **Decline events** that report a failed step to the PM.
- Failure handling that returns the withdrawn amount when the deposit is declined.

Process managers are the event-sourcing answer to distributed transactions. They maintain eventual consistency without distributed locks.

## Full Source

fidelis.py after chapter 9

```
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
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float


type TransferId = str


class DepositMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None
    transfer_id: TransferId | None = None


class WithdrawalMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None
    transfer_id: TransferId | None = None


class WithdrawalDeclined(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    transfer_id: TransferId
    reason: str


class DepositDeclined(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    transfer_id: TransferId
    reason: str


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
                    account_id=str(self.account_id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Account is closed",
                )
            )
            return
        self.raise_(
            DepositMade(
                account_id=str(self.account_id),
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
                    account_id=str(self.account_id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Insufficient funds",
                )
            )
            return
        self.raise_(
            WithdrawalMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
            )
        )

    def close(self, reason: str | None = None) -> None:
        self.raise_(AccountClosed(account_id=str(self.account_id), reason=reason))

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
    def on_withdrawal_declined(self, event: WithdrawalDeclined):
        pass  # A declined withdrawal leaves the balance unchanged

    @apply
    def on_deposit_declined(self, event: DepositDeclined):
        pass  # A declined deposit leaves the balance unchanged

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
    transfer_id: TransferId | None = None


class MakeWithdrawal(Command, part_of=Account):
    account_id: AccountId
    amount: float
    reference: str | None = None
    transfer_id: TransferId | None = None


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


class TransferInitiated(Event, part_of="Transfer"):
    transfer_id: TransferId
    source_account_id: AccountId
    destination_account_id: AccountId
    amount: float


class TransferCompleted(Event, part_of="Transfer"):
    transfer_id: TransferId


class TransferFailed(Event, part_of="Transfer"):
    transfer_id: TransferId
    reason: str


class Transfer(Aggregate, event_sourced=True):
    transfer_id: TransferId = auto(identifier=True)
    source_account_id: AccountId = field(max_length=50)
    destination_account_id: AccountId = field(max_length=50)
    amount: float
    status: str = field(max_length=20, default="INITIATED")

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
                transfer_id=str(transfer.transfer_id),
                source_account_id=source_account_id,
                destination_account_id=destination_account_id,
                amount=amount,
            )
        )
        return transfer

    def complete(self) -> None:
        self.raise_(TransferCompleted(transfer_id=str(self.transfer_id)))

    def fail(self, reason: str) -> None:
        self.raise_(TransferFailed(transfer_id=str(self.transfer_id), reason=reason))

    @apply
    def on_transfer_initiated(self, event: TransferInitiated):
        self.transfer_id = event.transfer_id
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


class InitiateTransfer(Command, part_of=Transfer):
    source_account_id: AccountId
    destination_account_id: AccountId
    amount: float


class CompleteTransfer(Command, part_of=Transfer):
    transfer_id: TransferId


class FailTransfer(Command, part_of=Transfer):
    transfer_id: TransferId
    reason: str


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
        return str(transfer.transfer_id)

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


class FundsTransferPM(
    ProcessManager,
    stream_categories=["fidelis::transfer", "fidelis::account"],
):
    transfer_id: TransferId
    source_account_id: AccountId
    destination_account_id: AccountId
    amount: float
    status: str = "new"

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


domain.config["logging"]["level"] = "WARNING"
domain.init()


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
        # process() returns None when Protean defers the command
        assert alice_id is not None
        assert bob_id is not None
        assert carol_id is not None
        domain.process(CloseAccount(account_id=carol_id, reason="Moved abroad"))

        accounts = current_domain.repository_for(Account)
        transfers = current_domain.repository_for(Transfer)

        def transfer(source_id: str, destination_id: str, amount: float) -> str:
            transfer_id = domain.process(
                InitiateTransfer(
                    source_account_id=source_id,
                    destination_account_id=destination_id,
                    amount=amount,
                )
            )
            status = transfers.get(transfer_id).status
            balance = accounts.get(alice_id).balance
            print(f"Transfer of ${amount:.2f}: {status}, Alice has ${balance:.2f}")
            return status

        # Bob's account accepts the deposit
        assert transfer(alice_id, bob_id, 3000.00) == "COMPLETED"
        # Carol's closed account declines the deposit, so Alice gets $500 back
        assert transfer(alice_id, carol_id, 500.00) == "FAILED"
        # Alice's account declines the withdrawal
        assert transfer(alice_id, bob_id, 20000.00) == "FAILED"

        assert accounts.get(alice_id).balance == 7000.00
        assert accounts.get(bob_id).balance == 8000.00
        print("\nAll checks passed!")
```

## Next

[Chapter 10: Entities Inside Aggregates →](https://docs.proteanhq.com/dev/tutorials/fidelis/10-entities-inside-aggregates/index.md)

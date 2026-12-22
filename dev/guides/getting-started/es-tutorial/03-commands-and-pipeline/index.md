# Chapter 3: Commands and the Processing Pipeline

Calling `account.deposit()` directly works for in-process code, but external APIs need a clear contract. Now we introduce **commands**, typed data objects that represent the intent to do something, and **command handlers** that receive those commands, load the aggregate from the event store, call the appropriate domain method, and persist the result.

## Defining Commands

Commands are imperative: they describe what we want to happen.

```
# fragment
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
```

Commands and events follow different naming conventions:

- **Commands** use imperative verbs: `OpenAccount`, `MakeDeposit`, `MakeWithdrawal`.
- **Events** (from the previous chapter) use past tense: `AccountOpened`, `DepositMade`, `WithdrawalMade`.

Commands express **intent** ("I want to make a deposit"). Events express **facts** ("A deposit was made"). This distinction matters. A command can be rejected, but an event is an immutable record of something that already happened.

Each command is linked to an aggregate via `part_of=Account`. This tells Protean which aggregate the command targets.

## The Command Handler

A command handler receives commands and orchestrates the work:

```
# fragment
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
```

The command handler follows a consistent pattern:

1. **Load** the aggregate from the repository (or create a new one)
1. **Call** the domain method with data from the command
1. **Save** the aggregate back to the repository

The handler is a thin coordinator. It does not contain business logic. The aggregate's methods contain the business logic (the `deposit()` and `withdraw()` methods we wrote in Chapter 2).

current_domain

`current_domain` is a thread-local reference to the active domain. Inside handlers, it gives you access to repositories and other domain services without passing the domain around explicitly.

## Processing Commands

The `domain.process()` method ties everything together:

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        # Open an account via a command
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        print(f"Account opened: {account_id}")

        # Make a deposit via a command
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
            )
        )

        # Make a withdrawal via a command
        domain.process(
            MakeWithdrawal(
                account_id=account_id,
                amount=150.00,
                reference="groceries",
            )
        )

        # Verify the final state
        repo = domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"Account: {account.holder_name}")
        print(f"Balance: ${account.balance:.2f}")  # 1000 + 500 - 150 = 1350

        assert account.balance == 1350.00
        print("\nAll checks passed!")
```

Run it:

```
$ python fidelis.py
Account opened: 5eb04301-f191-4bca-9e49-8e5a948f07f6
Account: Alice Johnson
Balance: $1350.00

All checks passed!
```

## How It Works

When you call `domain.process(OpenAccount(...))`, Protean:

1. Looks up the registered command handler for `OpenAccount`'s `part_of` aggregate (`Account`)
1. Calls the matching `@handle(OpenAccount)` method
1. The handler creates the aggregate, raises events, and persists it
1. Events are written to the event store
1. The command handler's return value is returned to the caller

For now we configure synchronous processing:

```
# fragment
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"
domain.config["logging"]["level"] = "WARNING"
domain.init()
```

The `logging` line sets Protean's log level to `WARNING` before `domain.init()` configures logging. Protean then prints only warnings and errors, and the script's output shows only what the script prints.

In Chapter 8, we will switch to asynchronous processing, where the Protean server handles commands and events in a separate process.

## Stream Categories

Behind the scenes, events are organized into **streams**. Each aggregate instance has its own stream:

- `fidelis::account-{id}`: Events for a specific account
- `fidelis::account`: The category stream containing all account events

Commands are dispatched through a command stream:

- `fidelis::account:command-{id}`: Commands for a specific account

Stream categories are derived from the aggregate's class name. You rarely need to think about them, but they become important when configuring subscriptions in Chapter 8.

## What We Built

- **Commands** (`OpenAccount`, `MakeDeposit`, `MakeWithdrawal`) that express intent with typed fields.
- A **Command Handler** that follows the load-mutate-save pattern.
- The **`domain.process()`** pipeline that routes commands to handlers.
- Synchronous processing for development.

The domain now has a clean external contract: submit a command, and the system handles the rest. Next, we will add business rules that protect the aggregate from invalid state transitions.

## Full Source

fidelis.py after chapter 3

```
from protean import Aggregate, Command, CommandHandler, Domain, Event, apply, handle
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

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
        if amount > self.balance:
            raise ValidationError({"amount": ["Insufficient funds"]})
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


domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"
domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Open an account via a command
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        print(f"Account opened: {account_id}")

        # Make a deposit via a command
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
            )
        )

        # Make a withdrawal via a command
        domain.process(
            MakeWithdrawal(
                account_id=account_id,
                amount=150.00,
                reference="groceries",
            )
        )

        # Verify the final state
        repo = domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"Account: {account.holder_name}")
        print(f"Balance: ${account.balance:.2f}")  # 1000 + 500 - 150 = 1350

        assert account.balance == 1350.00
        print("\nAll checks passed!")
```

## Next

[Chapter 4: Business Rules That Never Break →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/04-business-rules/index.md)

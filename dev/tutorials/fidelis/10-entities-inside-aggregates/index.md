# Chapter 10: Entities Inside Aggregates

Business accounts can have multiple authorized signatories. People who are allowed to operate the account. Each signatory has a name, role, and email. Now we add an **entity** inside the Account aggregate and learn how event-sourced aggregates handle child entities through events.

## Defining the Entity

An entity is an object with identity that is part of an aggregate:

```
# fragment
class AuthorizedSignatory(Entity, part_of="Account"):
    name: str = field(max_length=100)
    role: str = field(max_length=50, default="OPERATOR")
    email: str = field(max_length=255)
```

The entity is declared with `part_of=Account`. It cannot exist independently. It is always accessed and persisted through its parent aggregate.

## Events for Entity Operations

Adding and removing signatories are state changes, so the aggregate raises an event for each one:

```
# fragment
class SignatoryAdded(Event, part_of="Account"):
    account_id: AccountId
    signatory_name: str
    signatory_role: str
    signatory_email: str


class SignatoryRemoved(Event, part_of="Account"):
    account_id: AccountId
    signatory_email: str
```

## Connecting Entities to the Aggregate

The `Account` aggregate declares a collection of signatories with a `list[...]` annotation. Its `@apply` handlers add entities to that collection and remove them:

```
# fragment
    signatories: list[AuthorizedSignatory] = field(default_factory=list)

    def add_signatory(self, name: str, email: str, role: str = "OPERATOR") -> None:
        self.raise_(
            SignatoryAdded(
                account_id=str(self.account_id),
                signatory_name=name,
                signatory_role=role,
                signatory_email=email,
            )
        )

    @apply
    def on_signatory_added(self, event: SignatoryAdded):
        self.signatories.append(
            AuthorizedSignatory(
                name=event.signatory_name,
                role=event.signatory_role,
                email=event.signatory_email,
            )
        )
```

Key points:

- **`self.signatories.append()`** adds a child entity to the collection.
- During **event replay** (`from_events()`), the same `@apply` handler runs, rebuilding the entity collection from events.
- Protean generates an identifier for each signatory, because the handler passes none. Each replay generates a new one. To keep the same identifier, carry it on the event and pass it to the entity in the handler.

## The Rule

In event-sourced aggregates, **every state change happens through an event**, including entity creation and removal. You never modify the `signatories` collection directly. You raise an event, and the `@apply` handler does the mutation.

Because the `@apply` handler makes every change, each replay gives the same signatories, with the same names, roles and emails.

## What We Built

- An **AuthorizedSignatory** entity inside the Account aggregate.
- A **`list[AuthorizedSignatory]`** annotation to declare the entity collection.
- Events for entity lifecycle (**SignatoryAdded**, **SignatoryRemoved**).
- `@apply` handlers that use **`self.signatories.append()`** and **`self.signatories.remove()`**.
- The principle that entity changes flow through events, just like all other state.

That completes Part II. We have a growing platform with projections, event handlers, async processing, cross-aggregate coordination, and child entities. In Part III, we will face real-world challenges: changing requirements, performance problems, regulatory inquiries, and external integrations.

## Full Source

fidelis.py after chapter 10

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


class AuthorizedSignatory(Entity, part_of="Account"):
    name: str = field(max_length=100)
    role: str = field(max_length=50, default="OPERATOR")
    email: str = field(max_length=255)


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


class SignatoryAdded(Event, part_of="Account"):
    account_id: AccountId
    signatory_name: str
    signatory_role: str
    signatory_email: str


class SignatoryRemoved(Event, part_of="Account"):
    account_id: AccountId
    signatory_email: str




class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")
    signatories: list[AuthorizedSignatory] = field(default_factory=list)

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

    def add_signatory(self, name: str, email: str, role: str = "OPERATOR") -> None:
        self.raise_(
            SignatoryAdded(
                account_id=str(self.account_id),
                signatory_name=name,
                signatory_role=role,
                signatory_email=email,
            )
        )

    def remove_signatory(self, email: str) -> None:
        signatory = next((s for s in self.signatories if s.email == email), None)
        if signatory is None:
            raise ValidationError(
                {"signatories": [f"No signatory found with email '{email}'"]}
            )
        self.raise_(
            SignatoryRemoved(
                account_id=str(self.account_id),
                signatory_email=email,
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
    def on_signatory_added(self, event: SignatoryAdded):
        self.signatories.append(
            AuthorizedSignatory(
                name=event.signatory_name,
                role=event.signatory_role,
                email=event.signatory_email,
            )
        )


    @apply
    def on_signatory_removed(self, event: SignatoryRemoved):
        signatory = next(
            (s for s in self.signatories if s.email == event.signatory_email), None
        )
        if signatory:
            self.signatories.remove(signatory)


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


class AddSignatory(Command, part_of=Account):
    account_id: AccountId
    name: str
    email: str
    role: str = "OPERATOR"


class RemoveSignatory(Command, part_of=Account):
    account_id: AccountId
    email: str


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

    @handle(AddSignatory)
    def handle_add_signatory(self, command: AddSignatory):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.add_signatory(
            name=command.name,
            email=command.email,
            role=command.role,
        )
        repo.add(account)

    @handle(RemoveSignatory)
    def handle_remove_signatory(self, command: RemoveSignatory):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.remove_signatory(email=command.email)
        repo.add(account)


domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Open an account
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=5000.00,
            )
        )
        assert account_id is not None
        print(f"Account opened: {account_id}")

        # Add a signatory
        domain.process(
            AddSignatory(
                account_id=account_id,
                name="Bob Smith",
                email="bob@fidelis.com",
                role="MANAGER",
            )
        )
        print("Signatory added: Bob Smith")

        # Add another signatory
        domain.process(
            AddSignatory(
                account_id=account_id,
                name="Carol Davis",
                email="carol@fidelis.com",
                role="OPERATOR",
            )
        )
        print("Signatory added: Carol Davis")

        # Verify signatories
        repo = current_domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nAccount: {account.account_number}")
        print(f"Holder: {account.holder_name}")
        print(f"Balance: ${account.balance:.2f}")
        print(f"Signatories ({len(account.signatories)}):")
        for sig in account.signatories:
            print(f"  - {sig.name} ({sig.role}) <{sig.email}>")

        assert len(account.signatories) == 2
        assert account.signatories[0].name == "Bob Smith"

        # Remove a signatory
        domain.process(
            RemoveSignatory(
                account_id=account_id,
                email="bob@fidelis.com",
            )
        )
        print("\nSignatory removed: Bob Smith")

        # Verify removal
        account = repo.get(account_id)
        print(f"Signatories ({len(account.signatories)}):")
        for sig in account.signatories:
            print(f"  - {sig.name} ({sig.role}) <{sig.email}>")

        assert len(account.signatories) == 1
        assert account.signatories[0].name == "Carol Davis"
        print("\nAll checks passed!")
```

## Next

[Chapter 11: Upcasting Events When Requirements Change →](https://docs.proteanhq.com/dev/tutorials/fidelis/11-event-upcasting/index.md)

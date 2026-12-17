# Event-Sourced Repository

## Setup

The examples on this page use a standard `Product` aggregate and an event-sourced `Account` aggregate:

```python
from protean import Aggregate, Command, CommandHandler, Event
from protean.core.aggregate import apply
from protean.fields import Decimal, Identifier, String

class Product(Aggregate):
    name: String(required=True)

class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    owner_name: String(required=True)
    balance: Decimal(precision=19, scale=4, required=True)

class MoneyDeposited(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)

class MoneyWithdrawn(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)

class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    owner_name: String(required=True)
    balance: Decimal(precision=19, scale=4, default=0)

    @classmethod
    def open(cls, account_id, owner_name, balance):
        account = cls(account_id=account_id, owner_name=owner_name, balance=balance)
        account.raise_(
            AccountOpened(account_id=account_id, owner_name=owner_name, balance=balance)
        )
        return account

    def deposit(self, amount):
        self.raise_(MoneyDeposited(account_id=self.account_id, amount=amount))

    def withdraw(self, amount):
        self.raise_(MoneyWithdrawn(account_id=self.account_id, amount=amount))

    @apply
    def opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner_name = event.owner_name
        self.balance = event.balance

    @apply
    def deposited(self, event: MoneyDeposited):
        self.balance += event.amount

    @apply
    def withdrawn(self, event: MoneyWithdrawn):
        self.balance -= event.amount
```

## Custom ES Repository

The skill's "Event-sourced repository" section shows the `EventSourcedRepository` subclass. The domain raises `IncorrectUsageError` when it registers the class, in two cases:
- `part_of` is missing: "Repository `AccountRepository` should be associated with an Aggregate".
- The `part_of` aggregate does not have `event_sourced=True`: "Repository `AccountRepository` can only be associated with an Event Sourced Aggregate".

Once registered, `domain.repository_for(Account)` returns an instance of the subclass, so its custom methods are available.

## UnitOfWork Integration

A command handler runs inside an implicit UnitOfWork. Events from every aggregate added during the handler are written together when it commits, and none are written if the handler raises.

```python
class TransferMoney(Command, part_of=Account):
    source_id: Identifier(required=True)
    target_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)

class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(TransferMoney)
    def handle_transfer(self, command: TransferMoney):
        repo = current_domain.repository_for(Account)

        # Both operations happen within the same UnitOfWork
        source = repo.get(command.source_id)
        source.withdraw(command.amount)
        repo.add(source)

        target = repo.get(command.target_id)
        target.deposit(command.amount)
        repo.add(target)
        # All events committed together on handler exit
```

## Automatic Selection

Initialize the domain first, then ask for repositories inside a domain context. `repo.add()` only persists an aggregate with pending events (`aggregate._events`), generates a fact event when enabled, and commits through a UnitOfWork, starting one automatically when a command handler has not already started one. `repo.get()` checks the identity map first, then loads from the event store, replaying events through `@apply` methods to reconstruct state, and raises `ObjectNotFoundError` when no events exist for the identifier. Each event increments the aggregate's `_version`, and the event store checks that version against the stream's actual version on every save, raising `ExpectedVersionError` on a concurrent write:

```python
from decimal import Decimal as D

from protean import UnitOfWork, current_domain

domain.init()

with domain.domain_context():
    # For standard aggregates → returns standard repository
    repo = current_domain.repository_for(Product)

    # For ES aggregates → returns event-sourced repository
    repo = current_domain.repository_for(Account)

    # A command handler runs inside an implicit UnitOfWork, like this block
    with UnitOfWork():
        account = Account.open("ACC-001", "Alice", 1000.0)
        account.deposit(D("100.00"))    # Raises MoneyDeposited event
        repo.add(account)         # Events written to event store on UoW commit

    account = repo.get("ACC-001")
    # Internally: reads events from stream "<domain>::account-ACC-001"
    # Replays: AccountOpened → MoneyDeposited
    assert account.balance == D("1100.00")

    account = Account.open("ACC-002", "Bob", 1000.0)  # version: 0
    account.deposit(D("500.00"))   # version: 1
    account.withdraw(D("200.00"))  # version: 2
    assert account._version == 2
```

## Stream Naming

Events are stored in a stream named by the aggregate's stream category and identifier:

```
{stream_category}-{aggregate_id}
```

The stream category is `{domain_name}::{snake_case aggregate name}`, so for a domain named `banking` the stream is `banking::account-ACC-001`. Override the name part with `stream_category`; this example gives `banking::bank_account`:

```python
domain = Domain()

class Account(Aggregate, event_sourced=True, stream_category="bank_account"): ...
```

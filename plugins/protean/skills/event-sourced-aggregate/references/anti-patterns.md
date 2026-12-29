# Anti-patterns for Event-Sourced Aggregates

The examples on this page use these events and aggregates:

```python
from decimal import Decimal

from protean import Aggregate, Event, current_domain
from protean.core.aggregate import apply
from protean.fields import auto, field


class AccountOpened(Event, part_of="Account"):
    account_id: str
    owner_name: str = field(max_length=100)
    balance: Decimal = field(precision=19, scale=4)

class NameUpdated(Event, part_of="Account"):
    account_id: str
    name: str = field(max_length=100)

class OrderCreated(Event, part_of="Order"):
    order_id: str

class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    owner_name: str = field(max_length=100)
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="ACTIVE")

    @apply
    def account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner_name = event.owner_name
        self.balance = event.balance
        self.status = "ACTIVE"

class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    customer_name: str | None = field(max_length=100, default=None)

    @apply
    def order_created(self, event: OrderCreated):
        self.order_id = event.order_id
```

## 1. Missing @apply Handler for an Event

### The Problem

The `IncorrectUsageError` for a missing `@apply` method is raised on both paths: when `raise_()` is called, and when events are replayed through `from_events()` or `repo.get()`.

```python
class OrderArchived(Event, part_of="Order"):
    order_id: str

# No @apply method for OrderArchived!
# from_events() or repo.get() → IncorrectUsageError
```

### The Fix

```python
@apply
def archived(self, event: OrderArchived):
    self.status = "ARCHIVED"
```

## 2. Forgetting Initial Event in Factory

### The Problem

```python
# fragment
# WRONG: no creation event
@classmethod
def open(cls, account_id, owner_name):
    return cls(account_id=account_id, owner_name=owner_name)
```

With no events raised, the event-sourced repository's `add()` persists nothing (it no-ops when the aggregate has no events). A later `repo.get()` then raises `ObjectNotFoundError` because the stream is empty.

### The Fix

```python
@classmethod
def open(cls, account_id, owner_name):
    account = cls(account_id=account_id, owner_name=owner_name)
    account.raise_(
        AccountOpened(
            account_id=account_id, owner_name=owner_name, balance=account.balance
        )
    )
    return account
```

## 3. First Event's @apply Not Setting All Required Fields

### The Problem

`from_events()` creates a blank aggregate and applies all events through `@apply`. A field with a constant default starts with that value, and a field with a `list`, `set` or `dict` factory starts with an empty collection. Protean sets a `timestamp()` field from the event's time. Every other field starts as `None`. So does the identity, even with a constant default.

A field that refuses `None` and still holds `None` raises `ValidationError` keyed by the field. `raise_()` raises it at the first event, and a load raises it after the last event. Both also run every field check and every `post` invariant, so a value that only the constructor got does not satisfy an invariant.

```python
# fragment
# WRONG: @apply handler doesn't set all fields
@apply
def account_opened(self, event: AccountOpened):
    self.account_id = event.account_id
    # Missing: self.owner_name, so raise_() raises ValidationError
```

### The Fix

Set every required field in the first event's handler, as `account_opened` does in the `Account` class at the top of this page.

Put a value from any other factory on the event too. A replay does not call the factory of an aggregate field, such as `default_factory=datetime.date.today` or an `auto()` generator, because the value would differ on each load.

A child entity or value object that an `@apply` handler builds goes through its constructor. Each load then calls the factories of that object and generates an id for a child that gets none. Carry those values and the child's id on the event, and pass them to the object in the handler.

## 4. Using Standard Repository with ES Aggregate

### The Problem

A standard `Repository` subclass registered for an event-sourced aggregate raises `IncorrectUsageError`. The class statement passes, and `domain.init()` raises when it registers the repository. A state-based repository is the wrong persistence model for an ES aggregate.

```python
# fragment
# WRONG: standard repository for ES aggregate
class AccountRepository(Repository, part_of=Account):
    ...
```

### The Fix

Use the repository `repository_for()` returns, or declare `class AccountRepository(EventSourcedRepository, part_of=Account)`, as the skill's "Event-sourced repository" section shows.

## 5. Overly Large Events

### The Problem

An event that carries data unrelated to the change is expensive to store and process:

```python
# fragment
from typing import Any


# WRONG: event carries entire aggregate state
class ItemAdded(Event, part_of="Order"):
    order_id: str
    item: dict[str, Any] = field(default_factory=dict)  # Item details
    all_items: list[Any] = field(default_factory=list)  # All items (redundant!)
    # Calculated (redundant!)
    order_total: Decimal | None = field(precision=19, scale=4, default=None)
    # Not related to this change
    customer_details: dict[str, Any] = field(default_factory=dict)
```

### The Fix

```python
# CORRECT: event carries only what changed
class ItemAdded(Event, part_of="Order"):
    order_id: str
    item_id: str
    product_id: str = field(max_length=36)
    quantity: int
    unit_price: Decimal = field(precision=19, scale=4)
```

## 6. Forgetting to Raise Events in Business Methods

### The Problem

A direct assignment outside an `@apply` method raises `IncorrectUsageError`. The event-sourced repository stores only events, so a change that no event records would be gone on the next load:

```python
# fragment
# WRONG: direct mutation without event
class Account(Aggregate, event_sourced=True):
    def update_name(self, name):
        self.name = name  # Raises IncorrectUsageError: assigned outside an @apply method
```

### The Fix

```python
class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)

    def update_name(self, name):
        self.raise_(NameUpdated(account_id=self.account_id, name=name))

    @apply
    def name_updated(self, event: NameUpdated):
        self.name = event.name
```

## 7. Querying External State in @apply Methods

### The Problem

An `@apply` method runs again on every replay, so it must only set state from the event. A query to a database, an API or another aggregate can return a different answer on replay:

```python
# fragment
# WRONG: external query in @apply
@apply
def order_placed(self, event: OrderPlaced):
    self.status = "PLACED"
    customer = current_domain.repository_for(Customer).get(event.customer_id)
    self.customer_name = customer.name  # External dependency!
```

### The Fix

Put the data the handler needs in the event:

```python
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    customer_name: str = field(max_length=100)  # Include needed data

@apply
def order_placed(self, event: OrderPlaced):
    self.status = "PLACED"
    self.customer_name = event.customer_name
```

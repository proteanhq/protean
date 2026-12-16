# Anti-patterns for Event-Sourced Aggregates

The examples on this page use these events and aggregates:

```python
from protean import Aggregate, Event, current_domain
from protean.core.aggregate import apply
from protean.fields import Decimal, Identifier, String

class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    owner_name: String(required=True)
    balance: Decimal(precision=19, scale=4, required=True)

class NameUpdated(Event, part_of="Account"):
    account_id: Identifier(required=True)
    name: String(required=True)

class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    owner_name: String(required=True)
    balance: Decimal(precision=19, scale=4, default=0)
    status: String(default="ACTIVE")

    @apply
    def account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner_name = event.owner_name
        self.balance = event.balance
        self.status = "ACTIVE"

class Order(Aggregate, event_sourced=True):
    order_id: Identifier(identifier=True)
    status: String()
    customer_name: String()
```

## 1. Missing @apply Handler for an Event

### The Problem

The `IncorrectUsageError` for a missing `@apply` method is raised on both paths: when `raise_()` is called, and when events are replayed through `from_events()` or `repo.get()`.

```python
class OrderArchived(Event, part_of="Order"):
    order_id: Identifier(required=True)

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
    account.raise_(AccountOpened(account_id=account_id, owner_name=owner_name))
    return account
```

## 3. First Event's @apply Not Setting All Required Fields

### The Problem

`from_events()` creates a blank aggregate by setting every field to `None` directly, bypassing declared field defaults, then applies all events through `@apply`. The first event's `@apply` handler must set ALL fields including identity: any field it leaves unset stays `None`, never its declared default.

```python
# fragment
# WRONG: @apply handler doesn't set all fields
@apply
def account_opened(self, event: AccountOpened):
    self.account_id = event.account_id
    # Missing: self.owner_name, self.balance
```

### The Fix

Set every field in the first event's handler, as `account_opened` does in the `Account` class at the top of this page.

## 4. Using Standard Repository with ES Aggregate

### The Problem

A standard `Repository` subclass registered for an event-sourced aggregate raises `IncorrectUsageError`. It raises when `domain.register()` runs with `part_of` naming a class that is already event sourced, and `domain.init()` checks every registered repository again. A state-based repository is the wrong persistence model for an ES aggregate.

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
# WRONG: event carries entire aggregate state
class ItemAdded(Event, part_of="Order"):
    order_id: Identifier(required=True)
    item: Dict()  # Item details
    all_items: List()  # All items (redundant!)
    order_total: Decimal(precision=19, scale=4)  # Calculated (redundant!)
    customer_details: Dict()  # Not related to this change
```

### The Fix

```python
# CORRECT: event carries only what changed
class ItemAdded(Event, part_of="Order"):
    order_id: Identifier(required=True)
    item_id: Identifier(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)
    unit_price: Decimal(precision=19, scale=4, required=True)
```

## 6. Forgetting to Raise Events in Business Methods

### The Problem

A direct assignment changes the aggregate in memory only. With no event raised, `repo.add()` writes nothing, and the change is gone on the next load:

```python
# fragment
# WRONG: direct mutation without event
class Account(Aggregate, event_sourced=True):
    def update_name(self, name):
        self.name = name  # Won't persist: no event raised!
```

### The Fix

```python
class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    name: String()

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
    order_id: Identifier(required=True)
    customer_id: String(required=True)
    customer_name: String(required=True)  # Include needed data

@apply
def order_placed(self, event: OrderPlaced):
    self.status = "PLACED"
    self.customer_name = event.customer_name
```

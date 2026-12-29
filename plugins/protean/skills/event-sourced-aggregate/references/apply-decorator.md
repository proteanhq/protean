# The @apply Decorator

## Import

```python
from protean.core.aggregate import apply
```

## How It Works

The examples on this page use this `User` aggregate:

```python
from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import auto, field


class UserRegistered(Event, part_of="User"):
    user_id: str
    name: str = field(max_length=100)

class UserActivated(Event, part_of="User"):
    user_id: str

class UserArchived(Event, part_of="User"):
    user_id: str

class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    name: str = field(max_length=100)
    status: str = field(max_length=20, default="PENDING")

    @apply
    def registered(self, event: UserRegistered):
        self.user_id = event.user_id
        self.name = event.name
        self.status = "PENDING"

    @apply
    def activated(self, event: UserActivated):
        self.status = "ACTIVE"
```

### Method Signature

Each `@apply` method must:
1. Accept exactly **two** parameters: `self` and the event
2. The event parameter must have a **type annotation** with an Event class

```python
@apply
def activated(self, event: UserActivated):
    self.status = "ACTIVE"
```

### Validation

The decorator validates at class definition time:
- **Too many arguments**: Raises `IncorrectUsageError` if the method takes more than the event parameter; it must accept only `self` and one type-annotated event argument
- **Missing annotation**: Raises `IncorrectUsageError` if the event parameter is not type-annotated
- **Wrong type**: Raises `IncorrectUsageError` if the annotation is not an Event class (e.g., a Command)
- **Missing argument**: Raises `IncorrectUsageError` if no event parameter is provided

**What the check actually catches**: the "too many arguments" check counts type-annotated parameters, and the return annotation counts too. It raises only when that count goes over 2. It never counts the real parameter list, so an extra parameter with no type annotation passes at class definition time. `raise_()` invokes the `@apply` handler synchronously, so that shape fails with a `TypeError` on the first live `raise_()` call, and again on any later replay.

```python
# fragment
# WRONG, too many arguments
@apply
def activated(self, event: UserActivated, actor: str, reason: str):  # IncorrectUsageError
    ...

# WRONG, but NOT caught at definition: the extra parameter has no annotation.
# TypeError on the first live raise_() call.
@apply
def activated(self, event: UserActivated, extra):
    ...

# WRONG: missing type annotation
@apply
def activated(self, event):  # IncorrectUsageError
    ...

# WRONG: annotated with a Command, not an Event
@apply
def activated(self, command: ActivateUser):  # IncorrectUsageError
    ...
```

## Projection Maps

When the class statement registers the aggregate, Protean scans all `@apply` methods and builds two class-level maps:

1. **`_projections`**: Maps event fully-qualified name (FQN) to the set of `@apply` methods that handle it
2. **`_events_cls_map`**: Maps event FQN to the Event class itself

These maps are used during event replay to find the correct handler for each event. `domain.init()` builds them, so the example in [Missing Handler Error](#missing-handler-error) reads them after that call.

## Event Application Flow

### When raising events (live path)

```
# In business method:
self.raise_(event)
  → increments aggregate._version
  → appends event to aggregate._events
  → invokes matching @apply handler (wrapped in invariant checks via atomic_change)
  → @apply handler mutates state
```

The first event of a new aggregate must set the identity and every other field that starts as `None` and does not accept `None`, or `raise_()` raises `ValidationError`. The state that the event gives a blank aggregate must also pass every field check and every `post` invariant. Protean sets a `timestamp()` field from the event's time. The handler runs once when each value of the aggregate has the type of a blank aggregate's value and equals (`==`) it. An identity that Protean generated or that `_create_new()` set does not count. When a value differs, the aggregate holds a child entity, or the constructor received an identity, `raise_()` first applies the event to a blank aggregate, so the handler runs twice.

### When replaying events (loading from event store)

The same `@apply` methods run during replay via `from_events()` or `repo.get()`:

```
User.from_events(event_list)
  → creates blank aggregate via cls._create_for_reconstitution()
  → for each event: calls aggregate._apply(event)
    → looks up _projections for event FQN
    → calls matching @apply method(s)
    → method mutates aggregate state
    → increments _version
  → runs every field check and every post invariant once
```

## Naming Conventions

`@apply` method names should describe the state that results from the event:

| Event | @apply Method Name |
|-------|-------------------|
| `UserRegistered` | `registered` |
| `UserActivated` | `activated` |
| `OrderPlaced` | `placed` or `order_placed` |
| `MoneyDeposited` | `money_deposited` |

The method name is for readability. The decorator uses the type annotation to determine which event it handles.

## Using `_` for Unused Event Parameter

When the `@apply` method doesn't need data from the event, use `_` as the parameter name:

```python
@apply
def activated(self, _: UserActivated):
    self.status = "ACTIVE"  # No event data needed
```

## Missing Handler Error

If an event is applied but no `@apply` method is registered for it, an `IncorrectUsageError` is raised:

```python
from protean.exceptions import IncorrectUsageError
from protean.utils import fqn

domain.init()

# Once domain.init() builds the maps, the aggregate class has:
print(User._projections[fqn(UserActivated)])  # → {User.activated}
print(User._events_cls_map[fqn(UserActivated)])  # → UserActivated

with domain.domain_context():
    user = User.from_events([UserRegistered(user_id="U-001", name="Alice")])

    # User has no @apply method for UserArchived:
    try:
        user._apply(UserArchived(user_id="U-001"))
    except IncorrectUsageError as exc:
        print(exc)
        # → No @apply handler registered for event `...UserArchived` in `User`
```

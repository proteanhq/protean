# Events

DDD CQRS ES

Here is how to define an event, set when its handlers run, read its payload and version it. To learn what an event is and why the rest of the system reacts to it, see [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md).

## Define an event

Subclass `Event`. Name the class with a past-tense verb that says what happened, such as `OrderPlaced` or `PaymentProcessed`:

```
from enum import Enum

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Authentication")

type UserId = str


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class UserActivated(Event, part_of="User"):
    user_id: UserId


class UserRenamed(Event, part_of="User"):
    user_id: UserId
    name: str = field(max_length=50)


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str
    status: UserStatus | None = None

    def activate(self) -> None:
        self.status = UserStatus.ACTIVE
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name: str) -> None:
        self.name = name
        self.raise_(UserRenamed(user_id=self.user_id, name=name))
```

Events are always connected to an Aggregate class, specified with the `part_of` class keyword. An exception to this rule is when the Event class has been marked *Abstract*.

### Share fields through an abstract event

Use the `abstract` option to define a base event with shared fields that concrete events can inherit:

```
class Order(Aggregate):
    customer_name: str | None = field(max_length=100, default=None)


class BaseOrderEvent(Event, abstract=True):
    order_id: str
    occurred_at: datetime.datetime


class OrderPlaced(BaseOrderEvent, Event, part_of=Order):
    customer_name: str | None = field(max_length=100, default=None)


class OrderCancelled(BaseOrderEvent, Event, part_of=Order):
    reason: str | None = field(max_length=500, default=None)
```

Abstract events cannot be created: instantiating one throws `NotSupportedError`. They don't require `part_of` since they are never emitted to a stream.

______________________________________________________________________

## Set when handlers run

Set `event_processing` to `"sync"` to run the event handlers in the process that saves the aggregate. The default, `"async"`, leaves them to the Protean server. [Synchronous and asynchronous processing](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#synchronous-and-asynchronous-processing) says when each mode fits.

```
# Configure events to be processed synchronously
domain.config["event_processing"] = "sync"  # or "async"
```

In `domain.toml`:

```
event_processing = "sync"  # or "async"
```

Commands have a setting of their own, `command_processing`:

```
# Domain-wide configuration
domain.config["event_processing"] = "async"  # or "sync"
domain.config["command_processing"] = "sync"  # or "async"
```

Under `"async"`, start the server so that the handlers run:

```
protean server --domain path/to/domain.py
```

[`protean server`](https://docs.proteanhq.com/dev/reference/cli/runtime/server/index.md) lists every option of the command.

______________________________________________________________________

## Read the payload

`payload` returns the event's own fields as a dictionary. `to_dict()` returns the fields and the metadata that Protean adds. The [eventing reference](https://docs.proteanhq.com/dev/reference/api/eventing/index.md) describes each metadata field:

```
In [1]: user = User(user_id="1", name="<NAME>", email="<EMAIL>")

In [2]: user.activate()

In [3]: event = user._events[0]

In [4]: event
Out[4]: UserActivated(user_id='1')

In [5]: event.to_dict()
Out[5]:
{'user_id': '1',
 '_metadata': {'headers': {'id': 'authentication::user-1-0.1',
                           'time': '2026-10-07T03:44:25.153399+00:00',
                           'type': 'Authentication.UserActivated.v1',
                           'stream': 'authentication::user-1',
                           'traceparent': None,
                           'idempotency_key': None,
                           'deadline': None},
               'envelope': {'specversion': '1.0',
                            'checksum': 'cd9d7b681c5e44fab98ffa379db7c5ee5a143824dc235117339b54221ab2e2c8'},
               'domain': {'fqn': '__main__.UserActivated',
                          'kind': 'EVENT',
                          'origin_stream': None,
                          'stream_category': 'authentication::user',
                          'version': 1,
                          'sequence_id': '0.1',
                          'asynchronous': True,
                          'expected_version': None,
                          'priority': 0,
                          'correlation_id': None,
                          'causation_id': None},
               'event_store': None,
               'extensions': {}}}

In [6]: event.payload
Out[6]: {'user_id': '1'}
```

### Carry entity data in the payload

An event field holds a plain value or a value object. A field whose type names an entity or an aggregate raises `IncorrectUsageError` when the class statement runs. The check reads unions such as `Item | None`, type arguments such as `list[Item]`, and type aliases. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`.

Declare a value object with the fields the event needs, and use it as the type:

```
# fragment
class OrderLine(ValueObject):
    sku: str
    quantity: int


class OrderPlaced(Event, part_of=Order):
    order_id: str
    lines: list[OrderLine]
```

[Carry entity data in a value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects) shows how to write a value object that mirrors an entity.

## Version an event

Events have a default version of **1**.

You can set the version with the `__version__` class attribute:

```
class UserActivated(Event, part_of=User):
    __version__ = 2

    user_id: str
    activated_at: datetime.datetime
```

Equivalently, pass `version=` as a class keyword, keeping the version alongside the other options rather than inside the class body:

```
class UserActivated(Event, part_of=User, version=2):
    user_id: str
    activated_at: datetime.datetime
```

Use whichever reads better; declaring the version both ways on the same class raises an `IncorrectUsageError`. Commands accept the same `version=` option. The class statement of an abstract event or command leaves `version=` unapplied and unchecked, so a subclass inherits the `__version__` the abstract class declares or inherits, which is 1 by default.

When event schemas evolve, you can add defaulted fields, rename a field in place with [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from), retire an event with the `deprecated` and `superseded_by` class keywords, and register **upcasters** that transform old payloads to the current schema during deserialization. See the [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md) guide for the end-to-end workflow, the [Event Upcasting guide](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) for the upcaster mechanism, and the [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md) pattern for broader versioning strategies.

The configured version is reflected in `version` and `type` attributes of the generated event's metadata:

```
import json
from datetime import UTC, datetime

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Authentication")


class User(Aggregate):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    status: str = field(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")

    def login(self):
        self.raise_(UserLoggedIn(user_id=self.id))

    def activate(self):
        self.status = "ACTIVE"
        self.raise_(UserActivated(user_id=self.id))


class UserLoggedIn(Event, part_of="User"):
    user_id: str = field(identifier=True)


class UserActivated(Event, part_of="User"):
    __version__ = 2

    user_id: str
    activated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


domain.init()
with domain.domain_context():
    user = User(id="1", email="<EMAIL>", name="<NAME>")

    user.login()
    print(json.dumps(user._events[0].to_dict(), indent=4))

    """ Output:
    {
        "user_id": "1",
        "_metadata": {
            "headers": {
                "id": "authentication::user-1-0.1",
                "time": "2026-10-07T03:40:39.873068+00:00",
                "type": "Authentication.UserLoggedIn.v1",
                "stream": "authentication::user-1",
                "traceparent": null,
                "idempotency_key": null,
                "deadline": null
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": "cd9d7b681c5e44fab98ffa379db7c5ee5a143824dc235117339b54221ab2e2c8"
            },
            "domain": {
                "fqn": "__main__.UserLoggedIn",
                "kind": "EVENT",
                "origin_stream": null,
                "stream_category": "authentication::user",
                "version": 1,
                "sequence_id": "0.1",
                "asynchronous": true,
                "expected_version": null,
                "priority": 0,
                "correlation_id": null,
                "causation_id": null
            },
            "event_store": null,
            "extensions": {}
        }
    }
    """

    user.activate()
    print(json.dumps(user._events[1].to_dict(), indent=4))

    """ Output:
    {
        "user_id": "1",
        "activated_at": "2026-10-07T03:40:39.873535+00:00",
        "_metadata": {
            "headers": {
                "id": "authentication::user-1-0.2",
                "time": "2026-10-07T03:40:39.873555+00:00",
                "type": "Authentication.UserActivated.v2",
                "stream": "authentication::user-1",
                "traceparent": null,
                "idempotency_key": null,
                "deadline": null
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": "3b7ed6cf91868701792caba1d9e948b0f3a5a47c74586b60f970cfeb32c8b12a"
            },
            "domain": {
                "fqn": "__main__.UserActivated",
                "kind": "EVENT",
                "origin_stream": null,
                "stream_category": "authentication::user",
                "version": 2,
                "sequence_id": "0.2",
                "asynchronous": true,
                "expected_version": null,
                "priority": 0,
                "correlation_id": null,
                "causation_id": null
            },
            "event_store": null,
            "extensions": {}
        }
    }
    """
```

## Raise fact events

A fact event carries the full state of the aggregate. Set `fact_events=True` on the `Aggregate` subclass, and Protean generates the event class and raises the event. [Raise fact events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events) shows the generated event and lists the saves that raise one. [Fact Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#fact-events) explains when consumers need the full state.

______________________________________________________________________

## Common errors

The [errors table](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#event-errors) lists the common exceptions from declaring, building or raising an event. [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation) lists the errors that an invalid declaration raises.

______________________________________________________________________

See also

**Concept overview:** [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md): Domain events and their role in system communication.

**Next steps:**

- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How to raise events from aggregates and entities, store them, and change an event-sourced aggregate.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Consuming events and performing side effects.

**Guides:**

- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Track the full causal chain of commands and events.
- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): Transforming old event payloads to current schemas.

**Patterns:**

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Structuring events so consumers can process them reliably.
- [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): Using fact events for cross-context communication.
- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Managing event schema changes over time.
- [Message Tracing in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Design considerations for correlation and causation tracking.

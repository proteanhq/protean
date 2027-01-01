# Events

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define an event, set when its handlers run, read its payload and
version it. To learn what an event is and why the rest of the system reacts to it,
see [Events](../../concepts/building-blocks/events.md).

## Define an event

Subclass `Event`. Name the class with a past-tense verb that says what happened,
such as `OrderPlaced` or `PaymentProcessed`:

```python hl_lines="16-17 20-22 31-33 35-37"
--8<-- "guides/domain-definition/events/001/domain.py:full"
```

Events are always connected to an Aggregate class, specified with the
`part_of` class keyword. An exception to this rule is when the
Event class has been marked _Abstract_.

### Share fields through an abstract event

Use the `abstract` option to define a base event with shared fields that
concrete events can inherit:

```python
--8<-- "guides/domain-definition/events/004/domain.py:events"
```

Abstract events cannot be created: instantiating one throws
`NotSupportedError`. They don't require `part_of` since they are never
emitted to a stream.

---

## Set when handlers run

Set `event_processing` to `"sync"` to run the event handlers in the process that
saves the aggregate. The default, `"async"`, leaves them to the Protean server.
[Synchronous and asynchronous processing](../../concepts/building-blocks/events.md#synchronous-and-asynchronous-processing)
says when each mode fits.

```python
--8<-- "guides/domain-definition/events/005/domain.py:config"
```

In `domain.toml`:

```toml
event_processing = "sync"  # or "async"
```

Commands have a setting of their own, `command_processing`:

```python
--8<-- "guides/domain-definition/events/006/domain.py:config"
```

Under `"async"`, start the server so that the handlers run:

```shell
protean server --domain path/to/domain.py
```

[`protean server`](../../reference/cli/runtime/server.md) lists every option of
the command.

---

## Read the payload {#payload}

`payload` returns the event's own fields as a dictionary. `to_dict()` returns the
fields and the metadata that Protean adds. The
[eventing reference](../../reference/api/eventing.md) describes each metadata
field:

```shell hl_lines="12 36-37"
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

### Carry entity data in the payload {#entity-data-in-the-payload}

An event field holds a plain value or a value object. A field whose type
names an entity or an aggregate raises `IncorrectUsageError` when the class
statement runs. The check reads unions such as `Item | None`, type arguments
such as `list[Item]`, and type aliases. A quoted name raises once it
resolves, when the class statement runs or at `domain.init()`.

Declare a value object with the fields the event needs, and use it as the
type:

```python
# fragment
class OrderLine(ValueObject):
    sku: str
    quantity: int


class OrderPlaced(Event, part_of=Order):
    order_id: str
    lines: list[OrderLine]
```

[Carry entity data in a value object](value-objects.md#projecting-entities-into-value-objects)
shows how to write a value object that mirrors an entity.

## Version an event {#versioning}

Events have a default version of **1**.

You can set the version with the `__version__` class attribute:

```python hl_lines="2"
--8<-- "guides/domain-definition/events/007/domain.py:event"
```

Equivalently, pass `version=` as a class keyword, keeping the version alongside
the other options rather than inside the class body:

```python hl_lines="1"
--8<-- "guides/domain-definition/events/008/domain.py:event"
```

Use whichever reads better; declaring the version both ways on the same class
raises an `IncorrectUsageError`. Commands accept the same `version=` option.
The class statement of an abstract event or command leaves `version=`
unapplied and unchecked, so a subclass inherits the `__version__` the
abstract class declares or inherits, which is 1 by default.

When event schemas evolve, you can add defaulted fields, rename a field in
place with [`renamed_from`](../../reference/fields/arguments.md#renamed_from),
retire an event with the `deprecated` and `superseded_by` class keywords,
and register **upcasters** that transform old payloads to the current schema
during deserialization. See the
[Evolving Events Over Time](../evolving-events.md) guide for the end-to-end
workflow, the [Event Upcasting guide](../consume-state/event-upcasting.md) for
the upcaster mechanism, and the
[Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md)
pattern for broader versioning strategies.

The configured version is reflected in `version` and `type` attributes of the
generated event's metadata:

```python hl_lines="29 49 64 89 104"
--8<-- "guides/domain-definition/events/002/domain.py:full"
```

## Raise fact events {#fact-events}

A fact event carries the full state of the aggregate. Set `fact_events=True` on the
`Aggregate` subclass, and Protean generates the event class and raises the event.
[Raise fact events](../domain-behavior/raising-events.md#fact-events) shows the
generated event and lists the saves that raise one.
[Fact Events](../../concepts/building-blocks/events.md#fact-events) explains when
consumers need the full state.

---

## Common errors

The [errors table](../../reference/domain-elements/element-bases.md#event-errors)
lists the common exceptions from declaring, building or raising an event.
[Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation)
lists the errors that an invalid declaration raises.

---

!!! seealso "See also"
    **Concept overview:** [Events](../../concepts/building-blocks/events.md): Domain events and their role in system communication.

    **Next steps:**

    - [Raising Events](../domain-behavior/raising-events.md): How to raise events from aggregates and entities, store them, and change an event-sourced aggregate.
    - [Event Handlers](../consume-state/event-handlers.md): Consuming events and performing side effects.

    **Guides:**

    - [Correlation and Causation IDs](../observability/correlation-and-causation.md): Track the full causal chain of commands and events.
    - [Event Upcasting](../consume-state/event-upcasting.md): Transforming old event payloads to current schemas.

    **Patterns:**

    - [Design Events for Consumers](../../patterns/design-events-for-consumers.md): Structuring events so consumers can process them reliably.
    - [Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md): Using fact events for cross-context communication.
    - [Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md): Managing event schema changes over time.
    - [Message Tracing in Event-Driven Systems](../../patterns/message-tracing.md): Design considerations for correlation and causation tracking.

---
section: true
order: 350
checklist: migrate-data
---
## Two events or commands with one class name raise at `domain.init()`

An event or command's type string is `Domain.ClassName.vN`. It holds no module
and no aggregate. Before 0.19, a domain could register two events or commands
with one class name, such as a `Cancelled` event in an `orders` module and
another in a `shipments` module. At one version, both classes got one type
string, and a stored message of either class loaded as the class registered
last. At different versions, their upcasters joined one chain.

`domain.init()` now raises `ConfigurationError` when two events or commands
share a class name, at any versions. An event and a command with one name raise
too. `protean check` reports the same error. The message names each class by
its module and class name:

```python
# fragment
class Cancelled(Event, part_of=Order):  # in orders/events.py
    order_id: str


class Cancelled(Event, part_of=Shipment):  # in shipments/events.py
    shipment_id: str

# ConfigurationError: {'element': 'Events and commands in domain `Shop` must
# have unique class names: `Cancelled` (event orders.events.Cancelled, event
# shipments.events.Cancelled). Rename one class, or keep the newest version and
# add an upcaster from each older one.'}
```

The check also counts the fact event of each aggregate with `fact_events=True`
and the transition event of each process manager. Two aggregates named `Order`
with fact events collide on `OrderFactEvent`, and the message names the two
aggregates. Python can import one file under two module paths, such as
`shop.orders.events` and `orders.events`, which gives two classes with one name.
The message names that case, and the fix is to import the module under one
path.

Rename one class, such as `OrderCancelled`. A stored message keeps the type
string it was written with, so the stored messages of both classes still carry
`Shop.Cancelled.v1`. After the rename, the domain reads each `Shop.Cancelled.v1`
message as the class that kept the name `Cancelled`. A message of the renamed
class then fails validation with a `DeserializationError`, or loads as the other
class when the fields fit. When you rename both classes, reading a
`Shop.Cancelled.v1` message raises `DeserializationError`:

```text
Failed to deserialize message <message id>: Message type Shop.Cancelled.v1 is not registered with the domain.
```

Before you deploy the rename, rewrite the type of each stored message of the
renamed class. A stored message records the class that wrote it in
`metadata.domain.fqn`, such as `orders.events.Cancelled`. It also sits in a
stream of its aggregate, such as `shop::order-<id>`. Select the messages whose
`metadata.headers.type` is `Shop.Cancelled.v1` and whose `metadata.domain.fqn`
names the renamed class. Set their type to `Shop.OrderCancelled.v1`, in
`metadata.headers.type` and in the event store's own type column where it has
one.

When the two classes are two versions of one event, keep the class at the newest
version and delete the older class. Register an upcaster from each older
version, so every stored version loads as the newest class:

```python
# fragment
class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id: str
    currency: str = "USD"


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data
```

`domain.init()` also raises `ConfigurationError` for an upcaster whose
`event_type` is a class that the domain does not register but that shares its
name with a registered event or command. Before 0.19, the upcaster joined the
chain of the registered class. Pass the registered class as `event_type`.

An upcaster raises `IncorrectUsageError` for a `from_version` or
`to_version` of `True` or `False`. Before 0.19, it read `True` as version 1.
Write the version as an integer.

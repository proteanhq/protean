# Object Model

Applies to: DDD · CQRS · Event Sourcing

Domain elements in Protean have a common structure and share a few behavioral traits.

An element with fields takes keyword arguments only. A positional argument raises `TypeError`.

## Meta Options

Protean elements have a `meta_` attribute that holds the configuration options specified for the element.

Options are passed as class keywords on the class statement:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


class User(Aggregate, stream_category="account"):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None
```

```
In [1]: User.meta_
Out[1]:
{'stream_category': 'accounts::account',
 'abstract': False,
 'aggregate_cluster': User,
 'auto_add_id_field': True,
 'fact_events': False,
 'indexes': (),
 'is_event_sourced': False,
 'database': 'default',
 'schema_name': 'user',
 'limit': 100,
 'suppress_checks': (),
 'reserved': (),
 'deprecated': None}
```

### `abstract`

Every element kind takes the `abstract` class keyword. A class declared with `abstract=True` registers in no domain. Use it as a base that subclasses share. Creating an instance of an abstract aggregate, entity, value object, command, event, projection or process manager raises `NotSupportedError`.

Reading a stored event of a class with `abstract=True` and `part_of` raises `DeserializationError`. An event-sourced aggregate with such an event in its stream fails to load.

Note

Field orders are preserved in container elements.

## Pydantic validators and settings

An aggregate, entity, value object, command, event, query, projection or process manager is a Pydantic model. When Python creates the class, Protean checks it for these forms:

| On the class                                                                                                                              | Result                       | Replacement                                                                                                                                       |
| ----------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@model_validator`, in any mode                                                                                                           | `IncorrectUsageError`        | An `@invariant` on an aggregate, an entity or a value object, or a factory method that reshapes the input                                         |
| `@computed_field`, declared or inherited                                                                                                  | `IncorrectUsageError`        | [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) from `protean.fields`                             |
| `model_config` with a value of `extra`, `validate_assignment` or `validate_default` that differs from the one the Protean base class sets | `IncorrectUsageError`        | None. Remove the setting                                                                                                                          |
| `@field_validator` or `@validator`, declared on the class or taken from a mixin                                                           | `RemovedInProtean021Warning` | [`field(validators=[...])`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators), or a factory method that normalizes the value |
| `model_config` with any other setting that differs from the base class                                                                    | `RemovedInProtean021Warning` | `field(validators=[...])`, or a factory method that normalizes the value                                                                          |

Every base class sets `extra="forbid"` and `validate_default=True`. The bases of aggregates, entities, projections and process managers also set `validate_assignment=True`. On the other kinds, a `validate_assignment` setting gives the warning.

An element keeps the default model configuration when every `model_config` setting on the class, inherited settings included, has the value that its Protean base class sets.

A subclass of a domain class warns for each `@field_validator` or `@validator` in its own body. It also warns for one from a mixin, including one that replaces a validator of the same name on the domain class. It gives no warning for one that it only inherits from another domain class. A subclass of a class with a deprecated setting warns again. From 0.21.0, the deprecated forms raise.

## `from_dict`

Every element kind that declares fields has a `from_dict(data, *, rebuild=False)` class method. The method builds a new instance from a plain dict in create mode. With `rebuild=True`, it builds an instance from stored values in [rebuild mode](#rebuild-mode).

```
# fragment
class Address(ValueObject):
    street: str
    city: str


class LineItem(Entity, part_of="Order"):
    sku: str
    quantity: int = field(min_value=1)


class Order(Aggregate):
    customer: str
    shipping_address: Address | None = None
    items: list[LineItem] = field(default_factory=list)


order = Order.from_dict(
    {
        "customer": "Jane",
        "shipping_address": {"street": "1 Main St", "city": "Austin"},
        "items": [{"sku": "A-1", "quantity": 2}],
    }
)
```

### Create mode

`from_dict` builds the instance through the class constructor. Every field check, generated identity, default and create-time timestamp runs, as it does for `Order(...)`. The `post` invariants of an aggregate or a value object run too. An entity's invariants wait until an aggregate holds the entity. `from_dict` also sets a field declared `frozen=True`. The method leaves the caller's dict unchanged, nested dicts included.

### Nested dicts

`from_dict` builds each nested dict as an object of the class the field names. The nested dicts are:

- The value of a field annotated with a value object class or a child entity class
- Each item of a list of child entities
- Each item of a list or set of value objects
- Each value of a dict of value objects

In the example, `from_dict` builds `shipping_address` as an `Address` and each item as a `LineItem`. `from_dict` passes an object that is already built through unchanged.

The constructor, an assignment and `replace()` on a value object refuse a dict in each of these fields. So do `append()`, `extend()` and `+=` on a list of value objects or child entities of an aggregate, an entity or a projection. They raise `ValidationError` keyed by the field, and the message names `from_dict`:

```
ValidationError: {
    'shipping_address': ['Expected an Address object and got a dict. Build it with Address.from_dict(...).']
}
```

When a list, set or dict field holds several value objects, the message starts by naming the item:

- A list item by its position, as in `item 0:`
- A dict value by its key, as in `item 'home':`
- A set item by its value, as in `item {'city': 'Pune'}:`

A field that holds free-form JSON, such as [`dict[str, Any]`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#dict), takes a dict.

In create mode, `from_dict` calls the `from_dict` method of the nested class. In rebuild mode, it does not call a `from_dict` that the nested class overrides.

### One error for the whole tree

`from_dict` collects the failures of every nested build and of the outer class into one `ValidationError`. `from_dict` passes the remaining values to the outer class after each of these failures:

- **Refused key:** an underscore key or an `init=False` field, as [Refused input](#refused-input) describes.
- **Failed nested build:** a nested dict that its class refuses.
- **Absent value in rebuild mode:** an identifier, a time field or an `auto()` field that rebuild mode does not generate.
- **Stored value of the wrong type in rebuild mode:** the `_version` of an aggregate or the `_metadata` of an event or command.

After one of these failures, the error also names each remaining child entity value of the wrong type. A class that defines its own `__init__` does not get this error, because that method can convert the values.

A validator of the outer class can raise an exception that the constructor does not turn into a `ValidationError`, such as `RuntimeError`. The error then leaves out the field checks of the outer class. It keeps the failures in the list above and the child entity type errors.

A failure in a field annotated with a single child entity joins the outer field's name and the inner key with a dot, as in `shipment.code`. A failure in any other nested object keeps the inner key alone:

```
# fragment
Order.from_dict(
    {
        "shipping_address": {"street": "1 Main St"},
        "items": [{"sku": "A-1", "quantity": 0}],
    }
)
```

```
ValidationError: {
    'city': ['is required'],
    'quantity': ['Input should be greater than or equal to 1'],
    'customer': ['is required']
}
```

When two nested objects fail under one key, the key holds the messages of both. A message with the same text appears once.

A nested value object runs its `post` invariants when `from_dict` builds it, so the one error also holds their failures. When the input has no failed key, nested build or field check, an outer aggregate runs its `post` invariants and those of its nested entities. The `min_length`, `max_length` and `validators` rules of the aggregate's own child entity fields run with them, and one error holds both failures. In create mode, an omitted required child entity field is reported with failed field checks too. An outer entity runs no invariants. A nested entity's invariant error keeps the key that the invariant raises.

### Refused input

- **Underscore keys:** A key that starts with an underscore, such as `_version` or `_metadata`, raises `ValidationError` keyed by that key, with the message `is an internal key, and from_dict does not take it`. The rule holds in nested dicts too. An event or command dict from `to_dict()` carries `_metadata`, so create mode refuses it. Rebuild mode takes the `_version` of an aggregate, the `_metadata` of an event or command, and the link of a child entity when its `via` name starts with an underscore. It refuses every other underscore key.
- **`init=False` fields:** In create mode, a key that names a field declared `init=False` raises `ValidationError` keyed by the field, with the message `` is an `init=False` field, and from_dict does not take it without `rebuild=True` ``. The constructor raises `TypeError` for the same key. Rebuild mode takes the key.
- **Computed fields:** In create mode, a key that names a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field raises `ValidationError` keyed by the field. Rebuild mode ignores the key and computes the value.
- **Input that is not a dict:** A list, a string or `None` raises `TypeError` that names the class and the type, for example `Order.from_dict() takes a dict, but received list.`

### Rebuild mode

`from_dict(data, rebuild=True)` builds an object from the output of its `to_dict()`. Protean builds each aggregate, entity and projection that it loads from a database in this mode. It also builds each projection that it reads from a cache, and each aggregate that it loads from a snapshot, in this mode. A load calls no `from_dict` that a class defines for itself. A load from a database also takes the version of an aggregate from the stored record.

Protean also builds each event and command that it reads from a stored message in this mode. A stored message that the build refuses raises [`DeserializationError`](https://docs.proteanhq.com/dev/reference/exceptions/#deserializationerror).

```
# fragment
data = order.to_dict()
copy = Order.from_dict(data, rebuild=True)

assert copy.to_dict() == data
```

Rebuild mode takes the value of each field from the dict, `init=False` fields included. It ignores the value of a [`@computed` field](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields), which the method computes on each read. A string field with [`sanitize=True`](https://docs.proteanhq.com/dev/reference/fields/arguments/#sanitize) sanitizes the stored text too. Rebuild mode also builds each nested dict in rebuild mode, before the `before` validators of the outer field run. The `post` invariants run as in create mode. No `pre` invariant runs. The field checks run, with these exceptions:

- **Length of a UUID identifier:** The [36-character limit](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types) on an identifier with no `max_length` does not apply.
- **Time field that no event has set:** Rebuild mode accepts a stored `None` in a `timestamp()` field of an event-sourced aggregate or its entity. It also accepts one in the copy of any `timestamp()` field in a fact event.

The object differs from its source, or the build raises, in these cases:

- **Link from a child entity to its parent:** `to_dict()` leaves out the link. A child entity rebuilt alone holds `None` in its link field, such as `order_id`. A child entity rebuilt as part of its aggregate gets the link from the aggregate.
- **Field that no event has set yet:** An event-sourced aggregate from `_create_new()` has no events. The new object holds its identifier. A `timestamp()` field stays unset. A list of child entities is empty, and the build raises `ValidationError` keyed by the field when a [check of the field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) refuses an empty list. A field with a constant default, or with a `list`, `set` or `dict` factory, holds that value. Any other field holds `None`, and the build raises `ValidationError` keyed by the field when the field does not accept `None`.

Add the link to the dict, as in `{**line_item.to_dict(), "order_id": order.id}`, to keep it. A repository load reads the link from the stored row.

Rebuild mode generates no identity, and it fills no time field from the clock. An event or command keeps the message ID, time, correlation ID, causation ID and store positions of its stored `_metadata`. The class sets the version in it. A dict with no `_metadata` gets new metadata, stamped with the current time.

The kind of field decides what an absent key does:

| Absent key                                                                           | Result                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Identifier                                                                           | `ValidationError` keyed by the field. A stored `None` in the identifier of an aggregate, entity or projection raises it too                                                                                                                                                          |
| Time field, declared with `timestamp()`                                              | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |
| Time field of an event-sourced aggregate or its entity, and its copy in a fact event | The field stays unset, because an event sets it. A stored `None` also leaves it unset                                                                                                                                                                                                |
| Field declared with `auto()`                                                         | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |
| Copy of a child entity's identifier or unique field in a fact event                  | `None`                                                                                                                                                                                                                                                                               |
| Field with a default or a `default_factory`                                          | The default                                                                                                                                                                                                                                                                          |
| Child entity field                                                                   | The children stored for the identifier in the dict. When none are stored, an empty list, or `None` for a single child. The [checks of the field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) then run, and raise for a required field with no child |
| Any other required field                                                             | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |

```
# fragment
class Order(Aggregate):
    customer: str
    placed_at: datetime.datetime = timestamp(on="create")


Order.from_dict({"customer": "Jane"}, rebuild=True)
```

```
ValidationError: {'id': ['is required'], 'placed_at': ['is required']}
```

## Building from a value object

`OrderItem.from_value_object(item)` builds an aggregate or entity from a value object that declares the same fields. It fills these values, on the entity and on each child entity in the value object:

- **An identifier or unique field that holds `None`:** The field takes its default. The added `id` and an `auto()` identifier are generated. An identifier with no default raises `ValidationError`.
- **A `timestamp()` field that holds `None`:** The field takes the current time. On an event-sourced aggregate, the field takes no value from the value object, also when the value object holds a time. The event whose `@apply` method adds the entity sets the field.

`None` in any other field stays.

## Copies

`copy.copy(order)` and `order.model_copy()` make a shallow copy. `copy.deepcopy(order)` and `order.model_copy(deep=True)` make a deep copy.

| Copy                           | Aggregate it belongs to            | Child entities                                             |
| ------------------------------ | ---------------------------------- | ---------------------------------------------------------- |
| Shallow copy of an aggregate   | Itself                             | The same objects, which belong to the original             |
| Shallow copy of a child entity | None                               | The same objects, which belong to the original's aggregate |
| Deep copy of an aggregate      | Itself                             | Copies, which belong to the copy                           |
| Deep copy of a child entity    | A copy of the original's aggregate | Copies, which belong to that copied aggregate              |

[Entities of another aggregate](https://docs.proteanhq.com/dev/reference/fields/association-fields/#entities-of-another-aggregate) lists the parents that refuse a copy or its children.

### Shallow copy of an aggregate

The copy has its own field values, changed state and list of raised events. An assignment to a simple field of the copy runs the copy's invariants and marks only the copy changed. An open `atomic_change(order)` block does not cover the copy. Wrap changes that pass only as a whole in `atomic_change(copied)`.

A list call on the copy, such as `copied.items.append(item)`, leaves the children that `order` holds in memory as they are. The copy and `order` share each child object:

- A change to a shared child shows on both, and runs the invariants of `order`.
- An event raised through a shared child goes to `order`. A save of the copy does not store it.
- Adding or assigning a shared child to the copy raises `IncorrectUsageError`.
- On an event-sourced aggregate, an `@apply` method that runs on the copy and changes a field of a shared child raises `IncorrectUsageError`.
- Removing a shared child from the copy can clear the child's link to `order`. This happens when two fields of the aggregate hold that child class and one of them sets `via`. The next save of `order` stores the cleared link.

Use a deep copy to change or remove children, or to raise events through them.

### Shallow copy of a child entity

The copy belongs to no aggregate until you add it to one, so its `_owner` is `None`. When the original has joined an aggregate, an assignment to a simple field of the copy runs the invariants of the entity, also in an `@apply` method and during replay. It does not run the invariants of the aggregate, and `atomic_change(order)` does not defer the checks. To set values that pass only together, pass them in one call, such as `item.model_copy(update={"low": 10, "high": 20})`.

`raise_()` on the copy raises `ConfigurationError`. On a copy of an entity of an event-sourced aggregate, an assignment outside an `@apply` method raises `IncorrectUsageError`.

### Copies with `update`

`model_copy(update={...})` writes the values to the copy without a check, and the copy is not marked changed. It raises `IncorrectUsageError` in these cases:

- `update` names a child entity field, in a shallow or a deep copy.
- The object is an event-sourced aggregate or one of its entities, and the call runs outside an `@apply` method.

To change the children of a copy, assign the field on the copy or call `append` on its child list. These copies refuse the change:

| Copy                                                                                  | Refused change                                                     |
| ------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| Copy of an aggregate that is not event-sourced, or of one of its entities             | A change to a `frozen` child entity field raises `ValidationError` |
| Copy of an event-sourced aggregate or one of its entities, outside an `@apply` method | Every change raises `IncorrectUsageError`                          |
| In an `@apply` method, a deep copy of an entity and every copy of the aggregate       | Every change raises `IncorrectUsageError`                          |

In an `@apply` method, a shallow copy of a child entity accepts new children, also in a `frozen` field. Assigning a list that holds a child of the original raises `IncorrectUsageError`. To keep the existing children, call `append` for the new ones.

## Reflection

Protean provides reflection methods to explore container elements. Each of the below methods accept a element or an instance of one.

### `has_fields`

Returns `True` if the element encloses fields.

### `fields`

Return a dictionary of the fields in the element, keyed by field name, both explicitly defined and internally added.

Raises `IncorrectUsageError` if called on non-container elements like Application Services or Command Handlers.

### `declared_fields`

Return a dictionary of the declared fields, keyed by field name. This includes the identity field Protean adds automatically, but leaves out the internal `_version` and `_metadata` fields.

### `data_fields`

Return a dictionary of the data fields in this element, keyed by field name. Does not include metadata.

Raises `IncorrectUsageError` if called on non-container elements like Application Services or Command Handlers.

### `has_association_fields`

Returns `True` if element contains associations.

### `association_fields`

Return a dictionary of the association fields, keyed by field name.

Raises `IncorrectUsageError` if called on non-container elements.

### `id_field`

Return the identity field of this element, or `None` if there is no identity field.

### `has_id_field`

Returns `True` if the element has an identity field.

### `attributes`

Internal. Returns a dictionary of fields that generate a representation of data for external use.

Attributes include simple field representations of complex fields like value objects and associations.

Raises `IncorrectUsageError` if called on non-container elements

### `unique_fields`

Return a dictionary of the fields marked as unique, keyed by attribute name. These are the same keys `attributes` returns. The identity field is always unique.

Raises `IncorrectUsageError` if called on non-container elements.

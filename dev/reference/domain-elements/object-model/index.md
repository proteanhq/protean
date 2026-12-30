# Object Model

Applies to: DDD · CQRS · Event Sourcing

Domain elements in Protean have a common structure and share a few behavioral traits.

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

Note

Field orders are preserved in container elements.

## Pydantic validators and settings

An aggregate, entity, value object, command, event, query, projection or process manager is a Pydantic model. When Python creates the class, Protean checks it for these forms:

| On the class                                                                                                                              | Result                       | Replacement                                                                                                                                       |
| ----------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@model_validator`, in any mode                                                                                                           | `IncorrectUsageError`        | An `@invariant` on an aggregate, an entity or a value object, or a factory method that reshapes the input                                         |
| `model_config` with a value of `extra`, `validate_assignment` or `validate_default` that differs from the one the Protean base class sets | `IncorrectUsageError`        | None. Remove the setting                                                                                                                          |
| `@field_validator` or `@validator`, declared on the class or taken from a mixin                                                           | `RemovedInProtean021Warning` | [`field(validators=[...])`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators), or a factory method that normalizes the value |
| `model_config` with any other setting that differs from the base class                                                                    | `RemovedInProtean021Warning` | `field(validators=[...])`, or a factory method that normalizes the value                                                                          |

Every base class sets `extra="forbid"` and `validate_default=True`. The bases of aggregates, entities, projections and process managers also set `validate_assignment=True`. On the other kinds, a `validate_assignment` setting gives the warning.

An element keeps the default model configuration when every `model_config` setting on the class, inherited settings included, has the value that its Protean base class sets.

A subclass of a domain class warns for each `@field_validator` or `@validator` in its own body. It also warns for one from a mixin, including one that replaces a validator of the same name on the domain class. It gives no warning for one that it only inherits from another domain class. A subclass of a class with a deprecated setting warns again. From 0.21.0, the deprecated forms raise.

A domain decorator or `register()` moves a class that has no Protean base onto one, and drops the bases the class had. The result then depends on the class:

- **A plain Python class:** a `@field_validator`, `@validator` or `model_config` on one of its bases has no effect and gives no warning. A `@model_validator` that it inherits raises. If the class, or a base earlier in the method resolution order, replaces that validator with an ordinary method of the same name, the class is accepted.
- **A Pydantic `BaseModel` subclass:** the table applies to the validators and settings it declares and to those it inherits. Its constructor keeps the validation that Pydantic compiled for the `BaseModel`. The constructor refuses an undeclared value only if the `BaseModel` has `extra="forbid"`. It checks a default only if the `BaseModel` has `validate_default=True`. On an aggregate or an entity, input that passes this validation then raises `TypeError` or `AttributeError`. To get Protean's `extra` and `validate_default` settings, subclass the Protean base class.

## `from_dict`

Every element kind that declares fields has a `from_dict(data, *, rebuild=False)` class method. The method builds a new instance from a plain dict in create mode. With `rebuild=True`, it builds an instance from stored values in [rebuild mode](#rebuild-mode).

```
# fragment
class Address(ValueObject):
    street: String(required=True)
    city: String(required=True)


class LineItem(Entity, part_of="Order"):
    sku: String(required=True)
    quantity: Integer(min_value=1)


class Order(Aggregate):
    customer: String(required=True)
    shipping_address = ValueObject(Address)
    items = HasMany(LineItem)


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

`from_dict` builds each nested dict as an object of the class the field names. The nested dicts are the value of a `ValueObject` field, of a field annotated with a value object or child entity class or of a `HasOne` field, each item of a `HasMany` field, each item of a list or set of value objects and each value of a dict of value objects. On an aggregate or entity, each item of a `ValueObjectList` of value objects is a nested dict too. `ValueObjectList` is an [internal helper](https://docs.proteanhq.com/dev/api/fields/containers/#valueobjectlist). In the example, `from_dict` builds `shipping_address` as an `Address` and each item as a `LineItem`. `from_dict` passes an object that is already built through unchanged.

The constructor and an assignment refuse a dict in each of these fields. They raise `ValidationError` keyed by the field, and the message names `from_dict`:

```
ValidationError: {
    'shipping_address': ['Expected an Address object and got a dict. Build it with Address.from_dict(...).']
}
```

When a field annotation or a `List()` or `Dict()` field holds several value objects, the message starts by naming the item:

- A list item by its position, as in `item 0:`
- A dict value by its key, as in `item 'home':`
- A set item by its value, as in `item {'city': 'Pune'}:`

A field that holds free-form JSON, such as [`Dict()`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#dict), takes a dict.

In create mode, `from_dict` calls the `from_dict` method of the nested class. In rebuild mode, it does not call a `from_dict` that the nested class overrides.

### One error for the whole tree

`from_dict` collects the failures of every nested build and of the outer class into one `ValidationError`. `from_dict` passes the remaining values to the outer class after each of these failures:

- **Refused key:** an underscore key or an `init=False` field, as [Refused input](#refused-input) describes.
- **Failed nested build:** a nested dict that its class refuses.
- **Absent value in rebuild mode:** an identifier, a time field or an `auto()` field that rebuild mode does not generate.
- **Stored value of the wrong type in rebuild mode:** the `_version` of an aggregate or the `_metadata` of an event or command.

After one of these failures, the error also names each remaining `HasOne` or `HasMany` value of the wrong type. On a projection, it also names each remaining `ValueObject(...)` value whose check raises `ValidationError`. A class that defines its own `__init__` gets neither of these errors, because that method can convert the values.

A validator of the outer class can raise an exception that the constructor does not turn into a `ValidationError`, such as `RuntimeError`. The error then leaves out the field checks of the outer class. It keeps the failures in the list above, the association type errors and the `ValueObject(...)` errors of a projection. When the validator belongs to a `ValueObject(...)` field of a projection, the error leaves out only that field.

A failure in a `ValueObject(...)` field, a `HasOne` field or a field annotated with a child entity joins the outer field's name and the inner key with a dot. A failure in any other nested object keeps the inner key alone:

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
    'shipping_address.city': ['is required'],
    'quantity': ['Input should be greater than or equal to 1'],
    'customer': ['is required']
}
```

A nested value object runs its `post` invariants when `from_dict` builds it, so the one error also holds their failures. When the input has no failed key, nested build or field check, an outer aggregate runs its `post` invariants and those of its nested entities. The `min_length`, `max_length` and `validators` rules of the aggregate's own child entity fields run with them, and one error holds both failures. In create mode, an omitted required child entity field is reported with failed field checks too. An outer entity runs no invariants. A nested entity's invariant error keeps the key that the invariant raises.

### Refused input

- **Underscore keys:** A key that starts with an underscore, such as `_version` or `_metadata`, raises `ValidationError` keyed by that key, with the message `is an internal key, and from_dict does not take it`. The rule holds in nested dicts too. An event or command dict from `to_dict()` carries `_metadata`, so create mode refuses it. Rebuild mode takes the `_version` of an aggregate, the `_metadata` of an event or command, and the link of a `Reference` whose `referenced_as` name starts with an underscore. It refuses every other underscore key.
- **`init=False` fields:** In create mode, a key that names a field declared `init=False` raises `ValidationError` keyed by the field, with the message `` is an `init=False` field, and from_dict does not take it ``. The constructor raises `TypeError` for the same key. Rebuild mode takes the key.
- **Computed fields:** In create mode, a key that names a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field raises `ValidationError` keyed by the field. Rebuild mode ignores the key and computes the value.
- **Input that is not a dict:** A list, a string or `None` raises `TypeError` that names the class and the type, for example `Order.from_dict() takes a dict, but received list.`

### Rebuild mode

`from_dict(data, rebuild=True)` builds an object from the output of its `to_dict()`. Protean builds each aggregate, entity and projection that it loads from a database in this mode. It also builds each projection that it reads from a cache, and each aggregate that it loads from a snapshot, in this mode. A load calls no `from_dict` that a class defines for itself.

```
# fragment
data = order.to_dict()
copy = Order.from_dict(data, rebuild=True)

assert copy.to_dict() == data
```

Rebuild mode takes the value of each field from the dict, `init=False` fields included. It ignores the value of a [`@computed` field](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields), which the method computes on each read. A string field with [`sanitize=True`](https://docs.proteanhq.com/dev/reference/fields/arguments/#sanitize) sanitizes the stored text too. Rebuild mode also builds each nested dict in rebuild mode. The `post` invariants run as in create mode. No `pre` invariant runs. The field checks run, with these exceptions:

- **Required value object:** Rebuild mode accepts a stored `None` in a field that an aggregate, entity or projection declares with `ValueObject(Address, required=True)`. A repository load passes `None` when every column of the value object is empty.
- **Length of a UUID identifier:** The [36-character limit](https://docs.proteanhq.com/dev/reference/migration/v0-19/#an-identifier-stored-as-uuid-text-holds-36-characters) on an identifier with no `max_length` does not apply.
- **Time field that no event has set:** Rebuild mode accepts a stored `None` in a `timestamp()` field of an event-sourced aggregate or its entity. It also accepts one in the copy of any `timestamp()` field in a fact event or in a value object class made by `value_object_from_entity()`.

The object differs from its source, or the build raises, in these cases:

- **Optional `Reference` to another aggregate:** `to_dict()` leaves out the link, so the field of the new object holds `None`. The build raises no error.
- **Optional `Reference` from a child entity to its parent:** `to_dict()` leaves out the link here too. A child entity rebuilt alone holds `None` in its link field, such as `order_id`. A child entity rebuilt as part of its aggregate gets the link from the aggregate.
- **Required `Reference`:** The build raises `ValidationError` keyed by the field, on an aggregate and on a child entity.
- **Required value object that holds `None` after a load:** On an aggregate or an entity, `to_dict()` leaves out the key, and the build raises `ValidationError` keyed by the field.
- **Field that no event has set yet:** An event-sourced aggregate from `_create_new()` has no events. The new object holds its identifier. A `timestamp()` field stays unset. A list of child entities is empty, and the build raises `ValidationError` keyed by the field when a [check of the field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) refuses an empty list. A field with a constant default, or with a `list`, `set` or `dict` factory, holds that value. Any other field holds `None`, and the build raises `ValidationError` keyed by the field when the field does not accept `None`.

Add the link to the dict, as in `{**order.to_dict(), "customer_id": "c-1"}`, to keep it. A repository load reads the link from the stored row.

Rebuild mode generates no identity, and it fills no time field from the clock. An event or command keeps the message ID, time, correlation ID, causation ID and store positions of its stored `_metadata`. The class sets the version in it. A dict with no `_metadata` gets new metadata, stamped with the current time.

The kind of field decides what an absent key does:

| Absent key                                                                                                                                           | Result                                                                                                                                                                                                                                                                               |
| ---------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Identifier                                                                                                                                           | `ValidationError` keyed by the field. A stored `None` in the identifier of an aggregate, entity or projection raises it too                                                                                                                                                          |
| Time field, declared with `timestamp()`                                                                                                              | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |
| Time field of an event-sourced aggregate or its entity, and its copy in a fact event or in a value object class made by `value_object_from_entity()` | The field stays unset, because an event sets it. A stored `None` also leaves it unset                                                                                                                                                                                                |
| Field declared with `auto()`                                                                                                                         | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |
| Copy of an identifier or a unique field in a value object class made by `value_object_from_entity()`                                                 | `None`                                                                                                                                                                                                                                                                               |
| Field declared with `Auto()` and no default                                                                                                          | `None`                                                                                                                                                                                                                                                                               |
| Field with a default or a `default_factory`                                                                                                          | The default                                                                                                                                                                                                                                                                          |
| Child entity field                                                                                                                                   | The children stored for the identifier in the dict. When none are stored, an empty list, or `None` for a single child. The [checks of the field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) then run, and raise for a required field with no child |
| Any other required field                                                                                                                             | `ValidationError` keyed by the field                                                                                                                                                                                                                                                 |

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

Return a dictionary of the fields marked as unique, keyed by attribute name. These are the same keys `attributes` returns, so a field that sets `referenced_as` appears under that name. The identity field is always unique.

Raises `IncorrectUsageError` if called on non-container elements.

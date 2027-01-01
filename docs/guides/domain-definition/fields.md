# Fields

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Fields are the attributes you declare on aggregates, entities, value objects,
commands, and events. They define what data an element carries, which values
are valid, how defaults are supplied, and how relationships are expressed.

Here is the everyday work of **putting fields on a domain element**: picking
the right type, making a field required, giving it a default, constraining its
values, and hooking up relationships. For the full
list of field types and every argument they accept, see the
[Fields Reference](../../reference/fields/index.md).

## Declaring a field

Fields are declared inside a domain element. An annotation states the type,
and `field()` states the rules:

```python
--8<-- "guides/domain-definition/fields/001/domain.py:aggregate"
```

`field()` also sets a default:

```python
--8<-- "guides/domain-definition/fields/defining-fields/006/domain.py:full"
```

`name` and `born_on` are required. `nickname` and `loyalty_points` take their
defaults, and `default_factory=list` gives each `Customer` its own list.
`field()` also takes rule keywords, such as `max_length`. See
[Rule keywords on `field()`](../../reference/fields/arguments.md#rule-keywords-on-field).

See [Defining Fields](../../reference/fields/defining-fields.md) for the
rules on annotations and the types a field can hold.

---

## Choosing a field type

Protean groups field types into three families. Pick from the family that
matches the shape of the data you're modeling:

| You need to store...                                   | Use a... |
|---|---|
| A primitive value (string, number, date, boolean, id)   | [Simple field](../../reference/fields/simple-fields.md) |
| A list, dict, or embedded value object                 | [Container field](../../reference/fields/container-fields.md) |
| A relationship to another entity or aggregate          | [Association field](../../reference/fields/association-fields.md) |

A typical aggregate uses all three:

```python
--8<-- "guides/domain-definition/fields/002/domain.py:aggregate"
```

Lifecycle state gets its own type. Annotate the field with an `Enum`, and pass
`transitions` to `field()` when the value must move through a defined state
machine. See the [Status
Transitions](../domain-behavior/status-transitions.md) guide for patterns like
`atomic_change` and event-sourced flows.

---

<a id="making-a-field-required"></a>

## Required and optional fields

A field with no default is required, unless it is an `auto()` field, a
`timestamp()` field or a field with `init=False`. `email: str` declares a required field:

```python
--8<-- "guides/domain-definition/fields/003/domain.py:aggregate"
```

When you build a `Customer` without an email, Protean raises a
`ValidationError`. Its `messages` dict names the offending field:

```shell
In [1]: Customer(name="Jane Doe")
...
ValidationError: {'email': ['is required']}
```

A default makes a field optional. `name` takes `None` when the caller leaves it
out, because its annotation accepts `None` and its default is `None`. The
annotation alone does not make a field optional: `name: str | None` with no
default is required, and the caller can pass `None`.

The annotation and the default also decide whether a field accepts an empty
value:

| Declaration | Empty value |
|---|---|
| `body: str` | Refuses `""`, with or without a default |
| <code>notes: str &#124; None = None</code> | Accepts `""`, with or without the default |
| `slots: list[str]` | Refuses `[]`, and refuses `""` as an item |
| `tags: list[str] = field(default_factory=list)` | Accepts `[]` |

A `set` or `dict` field follows the same rule as a `list` field. When an empty
value is valid for a required field, declare it with `field(min_length=0)`, as
in `caption: str = field(min_length=0)`.

To accept `None` and refuse `""`, give an optional `str` field a `min_length` of 1:

```python
--8<-- "guides/domain-definition/fields/014/domain.py:aggregate"
```

```shell
In [1]: Customer(name="Jane Doe", nickname="")
...
ValidationError: {'nickname': ['String should have at least 1 character']}
```

See [Defining Fields](../../reference/fields/defining-fields.md#plain-type-style)
for the full rule.

Protean generates a value for an `auto()` field, and for the `id` field it adds
to an aggregate or entity that declares no identifier. An identifier declared
with `field(identifier=True)` is required unless it has a `default_factory`, and
it cannot have a `default`. See
[Identity](../../reference/domain-elements/identity.md) for how identity
generation is configured.

---

## Setting defaults

A field takes a literal value as its default. `field()` takes a callable as
`default_factory`. Pass the callable itself, so that Protean can call it at
construction time:

```python
--8<-- "guides/domain-definition/fields/004/domain.py:aggregate"
```

!!! note "A list or dict default needs a function"
    Each instance needs its own list, so pass the function that builds one, as in
    `tags: list[str] = field(default_factory=list)`. Use `default_factory=dict`
    for a `dict` field. A list or dict as the default, such as `= []` or
    `field(default={})`, raises `IncorrectUsageError` at class creation.

When a default needs to reference other field values (e.g. `total =
subtotal * (1 + tax_rate)`), compute it in a
[named factory classmethod](./aggregates.md#defaults-from-other-fields)
rather than in `field()`.

Protean never calls a `default`. A function, method,
class or `functools.partial` as `default` raises `IncorrectUsageError` at
class creation. See
[Defining Fields](../../reference/fields/defining-fields.md#plain-type-style).

---

## Constraining values

Most field types accept constraints as arguments. The common ones:

```python
--8<-- "guides/domain-definition/fields/005/domain.py:aggregate"
```

Annotate the field with an `Enum` when the set of values is reused across the
domain. See the
[Arguments reference](../../reference/fields/arguments.md) for the full
list of options.

### Sharing a field type

A `type` statement declares rules that several fields share. Annotate each
field with the type it declares:

```python
--8<-- "guides/domain-definition/fields/011/domain.py:aggregate"
```

Each field that uses `Email` refuses a value over 254 characters. A field adds
its own options in its own `field()`, as `contact_email` adds `unique=True`. A
shared type cannot set an option that describes one field, such as
`identifier`, `unique` or `default`. See
[Shared field types](../../reference/fields/defining-fields.md#shared-field-types)
for how the options combine.

### Enforcing uniqueness

Add `unique=True` to require that no two aggregates share the same value
for a field. Uniqueness is enforced by the underlying persistence store
when the aggregate is saved:

```python
--8<-- "guides/domain-definition/fields/006/domain.py:aggregate"
```

An event-sourced aggregate cannot declare `unique=True` on a field other than
its identifier. See [`unique`](../../reference/fields/arguments.md#unique) for
the reason.

A concrete aggregate, entity or projection cannot declare `unique=True` on a
field that can hold a dict, a list or a set. For a dict, hold the keys that must be
unique in a value object. Do the same for a list with a fixed number of parts. Every
field of that value object that is not `@computed` must refuse `None` and hold one
plain value. To refuse a repeated member of a list or a set, store one record per
member with a composite unique index. [`unique`](../../reference/fields/arguments.md#unique)
shows both.

For multi-field uniqueness, conditional (partial) uniqueness, or non-unique
indexes that speed up queries, declare an
[index on the aggregate](indexes.md) instead. Protean raises
`IncorrectUsageError` for `Index(..., unique=True)` on an event-sourced
aggregate or its entities. See
[Indexes on event-sourced aggregates](indexes.md#indexes-on-event-sourced-aggregates).

---

## Storing a computed value

Use `@computed` when Protean should work a value out from other fields and also
store it, so that you can query it. Annotate the type the method returns:

```python hl_lines="18-20"
--8<-- "guides/domain-definition/fields/013/domain.py:aggregate"
```

You read `order.total` with no call. Protean runs the method on every read, so
the total changes as soon as you add an item:

```shell
In [1]: order = Order(
   ...:     customer="Ann", items=[OrderItem(price=Decimal("5"), quantity=2)]
   ...: )

In [2]: order.total
Out[2]: Decimal('10')

In [3]: order.items.append(OrderItem(price=Decimal("7.50"), quantity=1))

In [4]: order.total
Out[4]: Decimal('17.50')
```

`to_dict()` includes the total. A save writes it to a column of its own, so you
can filter on it, as in `repo.query.filter(total__gt=100)`. A load ignores the
stored total and computes the value again.

You cannot set a computed value. `Order(customer="Ann", total=10)` raises
`ValidationError`, and `order.total = 10` raises `InvalidOperationError`.

An event records what happened, so an event class refuses `@computed`. Declare
the method with `@property` there, or give the event a field and fill it when
you raise the event. When the value does not need a column, use `@property` on
any element.

See [Computed fields](../../reference/fields/defining-fields.md#computed-fields)
for the rules on the method and its return type.

---

## Adding custom validation

For single-field format checks that go beyond length or numeric bounds (email
addresses, phone numbers, SKUs) pass a callable to `validators`:

```python
--8<-- "guides/domain-definition/fields/007/domain.py:aggregate"
```

Validators run on every assignment and raise `ValidationError` if the
value is rejected. Empty values (`None`, `""`, and empty collections) skip
validators, so an optional field left unset is never validated and your
validators do not need to be `None`-aware.

!!! tip "Single field vs. cross-field rules"
    Use `validators` when the rule involves **one field in isolation**.
    When a rule spans multiple fields ("shipping date must be after order
    date", "balance cannot go negative for USD") express it as an
    [invariant](../domain-behavior/invariants.md) on the aggregate or value
    object instead.

---

## Expressing relationships

Associations connect aggregates to the entities they own. The annotation names
the child entity and states how many of them the aggregate holds:

- `comments: list[Comment] = field(default_factory=list)`: The aggregate owns
  zero or more child entities.
- `comments: list[Comment]`: The aggregate owns one or more child entities.
- <code>shipment: Shipment &#124; None = None</code>: The aggregate owns at most
  one child entity.
- `shipment: Shipment`: The aggregate owns exactly one child entity.

The child declares no link to its parent. Protean adds the parent object and a
field with the parent's identity, such as `post` and `post_id` on `Comment`.

```python
--8<-- "guides/domain-definition/fields/008/domain.py:aggregate"
```

Aggregates never reference each other directly. Cross-aggregate links are
modeled as fields that hold the other aggregate's identity. See [Expressing
Relationships](./relationships.md) for the full treatment, including
bidirectional navigation, `via`, and shadow fields.

---

## Embedding value objects

When a group of fields always travels together and represents a single
concept (money, an address, a coordinate), promote them to a
[value object](./value-objects.md) and embed it by naming it in the annotation:

```python
--8<-- "guides/domain-definition/fields/009/domain.py:aggregate"
```

You pass the value as a `Money(...)` instance. The database stores it as one
column per inner field (`balance_currency`, `balance_amount`). A keyword with a
column name, such as `balance_currency="USD"`, raises a `ValidationError`.

---

## Mapping to a different storage name

Declare the name in a [database model](../change-state/database-models.md) when the persisted column or document key needs to differ
from the Python attribute name, typically when matching an existing database
schema:

```python
--8<-- "guides/domain-definition/fields/010/domain.py:aggregate"
```

The attribute on the aggregate stays `name`, but the persisted field is
`full_name`. Domain code reads and writes `person.name`. `attributes()`
lists the field as `name`, and `PersonMemoryModel.stored_names()` gives its
stored name.

---

## Deprecating a field

Mark a field as deprecated before you remove it. `since` is the version of your
application that deprecates the field, and `removal` is the version that will
remove it:

```python
--8<-- "guides/domain-definition/fields/012/domain.py:aggregate"
```

Write both versions as strings. `removal` is optional, and
`deprecated="2.1"` is the short form for a field with no removal version. The
field keeps working, so existing code can read and write `fax`.

[`protean check`](../../reference/cli/check.md) reports the field as
`DEPRECATED_FIELD`:

```shell
$ protean check --domain accounts.py --level info
...
    · DEPRECATED_FIELD: Field `Customer.fax` is deprecated since v2.1, scheduled
for removal in v2.3
```

The finding has the `info` level. It fails the check only when
[`[lint].level`](../../reference/configuration/index.md#lint) is `"info"`.
[Compatibility Checking](../../reference/compatibility/index.md) describes how a
removal at or after the `removal` version counts as expected. To retire an event,
see
[Evolving Events](../evolving-events.md#deprecate-and-supersede-an-old-event).

---

## Introspecting fields

To see what's declared on an element (during debugging, or inside a custom
behaviour) use the helpers in `protean.utils.reflection`:

```shell
In [1]: from protean.utils.reflection import declared_fields

In [2]: list(declared_fields(Post))
Out[2]: ['title', 'comments', 'id']
```

`attributes()` lists the stored attributes. On a child entity, it includes the
link that Protean adds, such as `post_id` on `Comment`.

---

## Common errors

| Exception | When it occurs |
|---|---|
| `ValidationError` | A required field is missing or empty, a length/numeric bound is violated, or a value isn't in the declared `choices`. Contains a `messages` dict keyed by field name. |
| `ValidationError` | A custom `validators` callable raises it. The message from the validator is preserved. |
| `ValidationError` | A `unique` field collides with an existing record at persistence time. |
| `IncorrectUsageError` | A field declared inside a value object is marked `unique=True` or `identifier=True`, value objects have no concept of identity. |
| `IncorrectUsageError` | A concrete aggregate, entity or projection declares `unique=True` on a field that can hold a dict, a list or a set. Raised at `domain.init()`. See [`unique`](../../reference/fields/arguments.md#unique). |
| `IncorrectUsageError` | A concrete aggregate, entity or projection declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. Raised at `domain.init()`. See [`unique`](../../reference/fields/arguments.md#unique). |
| `IncorrectUsageError` | A `field()` call has no type annotation, or an annotation that takes no `field()`, such as an aggregate class. The message names the field. See [Defining Fields](../../reference/fields/defining-fields.md#plain-type-style). |
| `ConfigurationError` | `domain.init()` finds a field annotation that names a class it cannot find, such as `"Addres"`. The message names the element, the field and the class name. |
| `IncorrectUsageError` | A `field()` rule keyword does not fit the annotated type, such as `max_value` on a `bool`. A field also raises it for `min_value` with `greater_than`, `max_value` with `less_than`, or a `pattern` that does not compile. See [Rule keywords on `field()`](../../reference/fields/arguments.md#rule-keywords-on-field). |

---

!!! seealso "See also"
    **Reference:**

    - [Fields Overview](../../reference/fields/index.md): All field types and options.
    - [Common Arguments](../../reference/fields/arguments.md): `default`, `choices`, `unique`, `validators`, and more.
    - [Simple Fields](../../reference/fields/simple-fields.md), [Container
      Fields](../../reference/fields/container-fields.md), [Association
      Fields](../../reference/fields/association-fields.md), Per-type specs.

    **Related guides:**

    - [Expressing Relationships](./relationships.md): Child entities, `via`, and shadow fields.
    - [Value Objects](./value-objects.md): Immutable, attribute-identified types.
    - [Validations](../domain-behavior/validations.md) and
      [Invariants](../domain-behavior/invariants.md), Single-field vs.
      cross-field rules.
    - [Status Transitions](../domain-behavior/status-transitions.md): Enforced lifecycle states on an `Enum` field with `transitions`.

    **Explanation:**

    - [Field system internals](../../concepts/internals/field-system.md): How Protean resolves field declarations and integrates with Pydantic.

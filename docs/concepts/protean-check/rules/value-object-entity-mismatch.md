# VALUE_OBJECT_ENTITY_MISMATCH

| | |
|---|---|
| **Code** | `VALUE_OBJECT_ENTITY_MISMATCH` |
| **Category** | `aggregate_design` |
| **Level** | `warning` |

## What it flags

The rule flags a value object that does not match the entity it is converted
to. `OrderItem.from_value_object(item)` passes the values of `item` to the
`OrderItem` constructor and compares no fields. The rule compares the fields of
the two classes and reports each of these:

- An entity field that the value object does not declare under the same name.
  The entity then takes the field's default, or raises `ValidationError` when
  the field is required. [Association fields](#association-fields) work
  differently.
- A field that both classes declare with a difference in one of the
  [compared options](#compared-options).

The rule reads calls to `from_value_object()` on an aggregate or entity, in
the methods that a registered element's own class body defines.
[Scope and limits](#scope-and-limits) lists the main calls it leaves out. The
rule reports one finding for each field and each pair of value object and
entity. The message names the first call for the pair. The rule orders the calls by the element's
full name with its module, such as `app.PlaceOrderHandler`, then by method name
and line number.

A field that only the value object declares gives no finding.

## Compared options

| Option | Compared |
|---|---|
| Type | The field's type, its Enum class, its value object class, and the type of a collection's items. For a field with a `serializer`, the type the serializer returns |
| Optional or required | `required`, and whether the type accepts `None` |
| Text length | `max_length`, `min_length` |
| Number limits | `min_value`, `max_value`, `greater_than`, `less_than`, `precision`, `scale` |

The rule does not compare the limits of a collection's items, such as those that
a shared type `Sku` with `max_length=5` sets in `list[Sku]`. A value object that
declares `list[str]` for that field gives no finding.

The rule compares no list of `choices`, `pattern`, validator, `converter` or
`serializer`. An Enum class passed as `choices` counts as the field's Enum class,
so the rule compares it. On an identifier or unique field, the rule does not compare
`required` or the `None` type, because `from_value_object()` drops a `None`
there.

The rule compares each type as the IR records it. The IR records only the first
collection of `dict[str, Any] | list[Any]`. The rule therefore gives no finding
when the other class declares the field as `dict[str, Any]`.

A field annotated `str` has a `min_length` of 1 unless it declares its own. A
field annotated `str | None` has none by default. `code: str` and
`code: str | None` therefore differ in `min_length` too.

## Skipped entity fields

The rule skips these entity fields:

- the `id` that Protean adds to a class with no identifier, or an `auto()` field.
- a field with `auto_now` or `auto_now_add`.
- a `timestamp()` field.
- a [`@computed`](../../../guides/domain-definition/fields.md#storing-a-computed-value) field.
- the link from a child entity to its parent.

The rule still reports two identifiers that `from_value_object()` fills when the
value object does not declare them: one with a `default` or a `default_factory`,
and one declared with `Identifier(identifier=True)`.

## Association fields

The rule always reports these entity fields, apart from the link to the parent:

- **`Reference`:** A value object cannot declare a `Reference`, so the rule
  reports the field as missing. For `vendor = Reference(Vendor)`, a value object
  that declares `vendor_id` still sets the link on the entity.
- **`HasMany` and `HasOne`:** A value object holds the children as value objects,
  such as `items: list[OrderItemPayload]`. The rule reports that field as a
  different type, and `from_value_object()` still builds the children from it.
  The rule does not compare `OrderItemPayload` with `OrderItem` for this field.

[Suppress the rule](#suppressing) for a value object that carries these values.

## Scope and limits

The rule finds the value object's class when the first positional argument has
one of these forms:

| Argument | Example |
|---|---|
| A field of a command or event parameter | `OrderItem.from_value_object(command.item)` |
| An item of a list or set field, from a `for` loop or the first `for` clause of a comprehension | `[OrderItem.from_value_object(item) for item in command.items]` |
| A value object built in the call | `OrderItem.from_value_object(OrderItemPayload(sku="A-1", quantity=2))` |
| A local name that holds a value object built in the method | `payload = OrderItemPayload(sku="A-1", quantity=2)`, then `OrderItem.from_value_object(payload)` |

The command or event parameter needs its class as the annotation, such as
`command: PlaceOrder`. The rule reports nothing for these cases:

- An aggregate or entity that defines or inherits its own `from_value_object()`,
  or a value object that defines or inherits its own `to_dict()`.
- An aggregate, entity, value object or message imported from a package that
  re-exports it. The import must name the module that defines the class.
- A class under another name, such as `Line = OrderItem`, or a method passed to a
  function, such as `map(OrderItem.from_value_object, command.items)`.
- A class whose name the module can bind again. The binding can be inside a
  top-level block such as `if` or `try`, under a `global` declaration in a
  function, or in a later `*` import.
- A method that the class body defines more than once, or defines inside a block
  such as `if`.
- A keyword argument, such as `OrderItem.from_value_object(vo=command.item)`, or
  a starred argument.
- A command field, or a local name assigned outside the comprehension, that a
  comprehension reads anywhere but in its first `for` clause. In
  `[OrderItem.from_value_object(item) for note in command.notes for item in command.items]`,
  the second `for` clause reads `command.items`.
- A command field that an inner comprehension reads inside the element of another
  comprehension, such as
  `[[OrderItem.from_value_object(item) for item in command.items] for note in command.notes]`.
- An `async for` loop or clause.
- An annotation in quotes, or a union such as `PlaceOrder | None`.
- A result of a function call, such as
  `OrderItem.from_value_object(self.payload_for(command))`.
- A parameter that is the value object itself, such as `item: OrderItemPayload`.
- A local name that holds value objects of two classes on two branches, or that
  `:=` assigns.
- A local name assigned from a command field, such as `item = command.item`.
- A call inside a nested function or a lambda.
- A call in a method that the element inherits from a class that is not
  registered, such as a mixin.
- A value object that is not registered with the domain, such as the class that
  a `ValueObjectFromEntity` field generates.

## Example

Flagged. The payload has a longer `max_length` for `sku` and no `quantity`:

```python
--8<-- "concepts/protean-check/rules/value-object-entity-mismatch/001/domain.py:flagged"
```

`protean check` reports:

```text
Value object `OrderItemPayload` does not declare field `quantity` of `OrderItem`. `app.PlaceOrderHandler.place, line 36` converts `OrderItemPayload` to `OrderItem`.
Field `sku` of value object `OrderItemPayload` differs from the same field of `OrderItem`: `max_length` is `50` on `OrderItemPayload` and `20` on `OrderItem`. `app.PlaceOrderHandler.place, line 36` converts `OrderItemPayload` to `OrderItem`.
```

Compliant. The payload declares both fields with the entity's types and limits:

```python
--8<-- "concepts/protean-check/rules/value-object-entity-mismatch/002/domain.py:compliant"
```

## How to fix

- For a missing field that is not an association, declare the field on the value
  object with the entity's type and limits.
- For an [association field](#association-fields), suppress the finding. No
  declaration on the value object clears it.
- For any other field that differs, change the declaration on the value object
  or the entity so that both state the same type and limits.

## Suppressing

Suppress the rule for one value object with `suppress_checks`. The finding
belongs to the value object, so the option goes on that class:

```python
--8<-- "concepts/protean-check/rules/value-object-entity-mismatch/003/domain.py:suppressed"
```

Or allow a fixed number of existing findings with the `[lint]` table:

```toml
[lint.suppressions]
VALUE_OBJECT_ENTITY_MISMATCH = 5   # allow the first 5 findings, fail on the 6th
```

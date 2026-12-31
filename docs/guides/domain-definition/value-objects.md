# Value Objects

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define a value object, embed it in an aggregate, check its rules and
replace its fields. To learn what a value object is and how two of them compare, see
[Value Objects](../../concepts/building-blocks/value-objects.md).

## Define a value object {#defining-a-value-object}

Subclass `ValueObject`, declare its fields, and attach a validator for the rules of a
single field. An email address has rules like these:

- It has an @ symbol.
- The part before the @ symbol holds only accepted characters, such as `.` or `_`.
- A valid domain follows the @ symbol.
- The domain is on the list of accepted domains, if you define one.
- The address has at most 254 characters.

`EmailValidator` checks the shape of the address, and `max_length` limits its length:

```python hl_lines="9-31 34-41"
--8<-- "guides/domain-definition/009/domain.py:full"
```

An invalid email address raises a `ValidationError`:

```shell
In [1]: Email(address="john.doe@gmail.com")
Out[1]: <Email: Email object ({'address': 'john.doe@gmail.com'})>

In [2]: Email(address="john.doegmail.com")
...
ValidationError: {'address': ['Invalid email address']}
```

!!!note
    This validator is an example. In an application, validate an email address with a
    [regex](https://emailregex.com/).

The [`ValueObject`](../../reference/domain-elements/element-bases.md#value-object)
reference lists each option the class statement accepts.

## Embed a value object {#embedding-value-objects}

Name the value object class in the annotation of an aggregate or entity field:

```python hl_lines="44-45"
--8<-- "guides/domain-definition/009/domain.py:full"
```

!!!note
    You can also put a Value Object's class name in quotes in the annotation.
    Protean resolves the name when the domain is initialized.
    This can help avoid the problem of circular references.

    ```python
    --8<-- "guides/domain-definition/value-objects/001/domain.py:aggregate"
    ```

You can supply an email address when you create a user object. The `Email`
value object runs its own validations.

```shell
...
In [1]: user = User(
   ...:     email=Email(address='john.doe@gmail.com'),
   ...:     name='John Doe',
   ...:     timezone='America/Los_Angeles'
   ...: )

In [2]: user.to_dict()
Out[2]:
{'email': {'address': 'john.doe@gmail.com'},
 'name': 'John Doe',
 'timezone': 'America/Los_Angeles',
 'id': '9b03b7ff-ccfa-41f8-9467-b98588aa4302',
 '_version': -1}
```

Supplying an invalid email address throws a `ValidationError`:

```shell
In [3]: User(
   ...:     email=Email(address='john.doegmail.com'),
   ...:     name='John Doe',
   ...:     timezone='America/Los_Angeles'
   ...: )
ValidationError: {'address': ['Invalid email address']}
```

## Assign a value {#assigning-values}

Pass the value object when you create the aggregate or entity that holds it:

```python hl_lines="20-21"
--8<-- "guides/domain-definition/010/domain.py:full"
```

`Balance` holds money, so `amount` is a `decimal.Decimal`. The shell sessions
import the class as `D`: `from decimal import Decimal as D`.

```shell
...
In [1]: account = Account(
   ...:     balance=Balance(currency="USD", amount=D("100.00")),
   ...:     name="Checking"
   ...:     )

In [2]: account.to_dict()
Out[2]:
{'balance': {'currency': 'USD', 'amount': '100.00'},
 'name': 'Checking',
 'id': '74731f8b-a58e-4666-858b-b2e57e42ce68',
 '_version': -1}
```

A keyword such as `balance_currency="USD"` raises a `ValidationError` that
says to pass `balance=Balance(...)` instead.

To change the balance, assign a new `Balance` object. A value object
[refuses a change to its own fields](../../concepts/building-blocks/value-objects.md#value-objects-are-immutable).

## Nest value objects {#nested-value-objects}

Name one value object class in the annotation of a field of another:

```python
--8<-- "guides/domain-definition/value-objects/002/domain.py:value_objects"
```

A value object can also name a nested value object by a string, such as
`location: "GeoLocation | None" = None`. The nested class can then come later in
the module or live in another module. When the defining function or module
already holds the name, Pydantic resolves it as Python defines the class.
Otherwise Pydantic resolves it at `domain.init()`. It searches the defining function first, then the
registered value objects, then the defining module. A name that two registered
value objects share is left out of that search.
`domain.init()` raises `ConfigurationError` when no place holds a name in the
annotation.

The domain resolves these names in its registered value objects. It also
resolves them in the value objects that a registered element embeds by class,
as `address: Address | None` or `addresses: list[Address]`.

Build a nested value object and pass it in:

```python
--8<-- "guides/domain-definition/value-objects/002/domain.py:nested"
```

The aggregate takes a value object, and has no attribute for a column name. A keyword or an
assignment such as `address_city="Springfield"` raises a `ValidationError` that
says to pass `address=Address(...)` instead. A repository filter names the
attribute by its path, as in `filter(address__city="Springfield")`.

[Values, columns and options](../../reference/fields/container-fields.md#annotation-form)
lists the database columns that an embedded value object gets.

## Build a value object from a dictionary

`from_dict` builds an object from a dictionary, such as the body of an API
request. It builds each nested dictionary as the value object its field
declares:

```python
--8<-- "guides/domain-definition/value-objects/003/domain.py:dict"
```

The constructor refuses a dictionary where it expects a value object:

```python
# fragment
Account(balance={"currency": "USD", "amount": D("100.00")}, name="Checking")
# ValidationError: {'balance': ['Expected a Balance object and got a dict. Build it with Balance.from_dict(...).']}
```

An assignment raises the same error. See
[`from_dict`](../../reference/domain-elements/object-model.md#from_dict) for the
keys it takes and the errors it raises.

## Enforce a rule across fields {#invariants}

Write an `@invariant.post` method for a rule that needs more than one field. Protean
runs it each time a value object is created, and when a repository loads one:

```python hl_lines="14-17"
--8<-- "guides/domain-definition/012/domain.py:full"
```

```shell hl_lines="3"
In [1]: Balance(currency="USD", amount=D("-100.00"))
...
ValidationError: {'balance': ['Balance cannot be negative for USD']}
```

### Choose a validator or an invariant

- When the rule needs one field, such as "is this a valid phone number?", attach a
  validator to the field, as in `validators=[EmailValidator()]`.
- When the rule needs two or more fields, such as "balance cannot be negative for
  USD", write an `@invariant.post` method.

[When Protean checks an invariant](../../concepts/foundations/invariants.md#when-protean-checks-an-invariant)
lists the moments an invariant runs.
[Validation Layering](../../patterns/validation-layering.md) assigns each kind of
check to a layer.

## Compute a default from other fields {#defaults-from-other-fields}

Compute a default that depends on other attributes in a factory classmethod, by
the rule in
[Compute a default from other fields](./aggregates.md#defaults-from-other-fields) in
the aggregates guide:

```python
--8<-- "guides/domain-definition/value-objects/004/domain.py:value_object"
```

`Duration.between` sets `total_seconds` to `3600.0` for a start and end one
hour apart.

## Replace fields {#replacing-fields}

Call `replace()` to create a new instance with some fields changed, as
`dataclasses.replace()` does:

```python
--8<-- "guides/domain-definition/value-objects/005/domain.py:replace"
```

`replace()` copies the current field values, except those of `@computed` fields,
overlays the provided keyword arguments, and constructs a new instance of the
same class. The new instance computes its own `@computed` values. Invariants are
re-validated on the new instance, so invalid replacements are rejected. Here
`Balance` is the version from [Enforce a rule across fields](#invariants), which rejects negative
USD amounts:

```python
# fragment
--8<-- "guides/domain-definition/012/domain.py:full"

--8<-- "guides/domain-definition/value-objects/006/domain.py:replace"
```

Passing `field=None` explicitly sets the field to `None`. It does not keep the
old value. Only omitted fields retain their original values:

```python
--8<-- "guides/domain-definition/value-objects/007/domain.py:replace"
```

Unknown field names raise `IncorrectUsageError`:

```python
--8<-- "guides/domain-definition/value-objects/006/domain.py:unknown"
```

`replace()` also works with nested value objects. Pass a new value object
instance for the nested field, or omit it to preserve the original.

## Carry entity data in a value object {#projecting-entities-into-value-objects}

A command or an event holds a value object in place of an entity, such as the
`OrderItem` data in a `PlaceOrder` command.

Write the value object class, and declare each field that the message carries.
Give each field the entity's type and limits, such as `max_length`, `precision`
and `scale`, so that the command refuses a value that the entity would refuse:

```python
--8<-- "guides/domain-definition/value-objects/009/domain.py:derive"
```

Three kinds of entity field need a decision:

- **Identity fields are optional**: Declare `id: str | None = None`, so that the
  caller can leave out the identity of a new item. A value object refuses
  `identifier=True` and `unique=True`.
- **The link to the parent stays out**: Protean adds `order` and `order_id` to
  `OrderItem`, and sets them when the item joins an order.
- **Child entities become value objects**: Write a value object for each child
  entity, and annotate the field with it, such as `list[OrderItemVO]`.

A payload can carry fewer fields than the entity. `OrderItemPayload` leaves out
`internal_notes`:

```python
--8<-- "guides/domain-definition/value-objects/009/domain.py:custom"
```

### Put the payload in a command {#inline-field-descriptor}

Annotate the field of the command or event with the value object class:

```python
--8<-- "guides/domain-definition/value-objects/009/domain.py:command"
```

### Convert the payload back to an entity

Call the `from_value_object()` classmethod on the entity, for example in a command
handler:

```python
--8<-- "guides/domain-definition/value-objects/009/domain.py:handler"
```

`from_value_object()` drops each `None` in an identifier, unique or `timestamp()`
field of the value object and of its nested children. Protean then generates each
identifier declared with `auto()` or a `default_factory`, and the added `id`. It
also fills the times and constructs the entity. An identifier with no default,
such as `sku: str = field(identifier=True, max_length=20)`, raises
`ValidationError` when the value object holds `None` for it. An entity of an event-sourced aggregate, and each child in it,
takes no time from the value object. An event sets those times.

### Find fields missing from a payload {#payload-written-by-hand}

`protean check` compares a payload with the entity it converts to. This
`OrderItemPayload` leaves out a field of `OrderItem`:

```python
# fragment
--8<-- "guides/domain-definition/value-objects/010/domain.py:payload"
```

The handler converts each payload with the same `from_value_object()` call:

```python
# fragment
--8<-- "guides/domain-definition/value-objects/010/domain.py:handler"
```

`OrderItem` has a `gift_note` field that `OrderItemPayload` does not declare. The
handler runs, and every item has `gift_note` set to `None`. `protean check`
reports the missing field:

```text
Value object `OrderItemPayload` does not declare field `gift_note` of `OrderItem`. `ordering.PlaceOrderHandler.place, line 44` converts `OrderItemPayload` to `OrderItem`.
```

Add `gift_note: str | None = None` to `OrderItemPayload` to clear the finding.
[`VALUE_OBJECT_ENTITY_MISMATCH`](../../reference/check-rules/value-object-entity-mismatch.md)
lists the options the rule compares and the calls it reads.

### Get value objects in fact events {#fact-event-refactoring}

A [fact event](./events.md#fact-events) carries the child entities of its
aggregate as value objects. Protean generates these value objects when the
aggregate sets `fact_events=True`, so you write none.

## Common errors

The [errors table](../../reference/domain-elements/element-bases.md#value-object-errors)
lists the common exceptions from declaring, creating or changing a value object.
[Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation)
lists the errors that an invalid declaration raises.

---

!!! seealso "See also"
    **Concept overview:** [Value Objects](../../concepts/building-blocks/value-objects.md): Immutable objects defined by their attributes, not identity.

    **Decision guidance:** [Choosing Element Types](../../concepts/building-blocks/choosing-element-types.md): When to use a value object vs. an entity.

    **Patterns:**

    - [Replace Primitives with Value Objects](../../patterns/replace-primitives-with-value-objects.md): When and why to wrap raw types in domain-specific value objects.
    - [Validation Layering](../../patterns/validation-layering.md): Where value object validation fits in the overall validation strategy.
    - [Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md): How fact events use entity-to-VO projection for cross-context state transfer.

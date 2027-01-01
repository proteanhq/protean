# Value Objects

## Why Value Objects?

Domain code often represents a domain concept as a raw primitive: a `str` for an email address, a `float` for a monetary amount, two `float`s for GPS coordinates. Raw primitives are one of the most common sources of bugs in domain code. Validation logic is duplicated in every place that uses the value. No single place enforces the rules, so the code accepts invalid states. The code also stops saying what a value means ("What does this `str` parameter actually represent?").

Value objects solve the problems of raw primitives by wrapping related attributes and their validation rules into a single, immutable, self-validating concept. An `Email` value object guarantees that every instance is a well-formed email address. A `Money` value object keeps amount and currency together so you never accidentally add dollars to euros.

Value objects are immutable domain elements that are distinguished by their properties rather than their identity. They are used to represent concepts in the domain that have no unique identity but are defined by their attributes.

## Facts

### Value Objects are immutable.

Once created, the state of a value object cannot be changed. Because value objects are immutable, they preserve their integrity and consistency. To change a value, code replaces the whole object, so every invariant holds at all times.

The shell sessions on this page use this `Balance`, and import `Decimal` as `D`:

```
import decimal

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)
```

An assignment to a field raises `IncorrectUsageError`:

```
In [1]: bal1 = Balance(currency='USD', amount=D('100.00'))

In [2]: bal1.currency = "CAD"
...
IncorrectUsageError: "Value Objects are immutable and cannot be modified once created"
```

A list, dict or set field value refuses in-place changes too. A call such as `append()` or an item assignment raises the same `IncorrectUsageError`. [In-place changes](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) states which nested values refuse changes. To change one, build a new list, dict or set and pass it to [`replace()`](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#replacing-fields).

Protean does not refuse `del balance.amount`. The statement removes the value, and the object no longer equals another `Balance` with the same values.

### Value Objects are defined by their attributes.

The identity of a value object is based entirely on its attributes. Two value objects with the same attribute values are considered equal, regardless of their instance:

```
In [1]: bal1 = Balance(currency='USD', amount=D('100.00'))

In [2]: bal2 = Balance(currency='USD', amount=D('100.00'))

In [3]: bal3 = Balance(currency='CAD', amount=D('100.00'))

In [4]: bal1 == bal2
Out[4]: True

In [5]: bal1 == bal3
Out[5]: False
```

Value objects compare and hash the values of their fields, except [`@computed`](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#storing-a-computed-value) fields. `D('100.0')` and `D('100.00')` therefore count as the same amount. A `Balance` holding one equals a `Balance` holding the other, and both hash the same. `to_dict()` still keeps each amount as it was given, so the two render as `"100.0"` and `"100.00"`. A value object never equals a value object of a different class, including a subclass, even when the field values match.

### Value Objects have no identity.

One instance of a value object can take the place of another instance with the same values. No feature that relates to identity or uniqueness applies to a value object.

A field marked `unique=True` or `identifier=True` raises `IncorrectUsageError`:

```
In [1]: class Balance(ValueObject):
   ...:     currency: str = field(max_length=3, unique=True)
   ...:     amount: decimal.Decimal = field(precision=19, scale=4)
...
IncorrectUsageError: "Value Objects cannot contain fields marked 'unique' (field 'currency')"
```

A value object also has no `id_field`. Asking for it returns `None`:

```
In [4]: from protean.utils.reflection import id_field

In [5]: id_field(Balance) is None
Out[5]: True
```

### Value Objects are hashable.

A value object is immutable and compares by value, so code can use it as a dictionary key or put it in a set:

```
# fragment
prices: dict[Balance, str] = {}
prices[Balance(currency="USD", amount=D("9.99"))] = "budget"
prices[Balance(currency="USD", amount=D("99.99"))] = "premium"

unique_emails: set[Email] = set()
unique_emails.add(Email(address="a@b.com"))
unique_emails.add(Email(address="c@d.com"))
```

`hash()` hashes the value of a field whose type hashes by value, such as an `int`, a `datetime.date`, a `str` without `choices`, a `str | None` or a nested value object. When one of these fields holds an unhashable value, `hash()` raises a `TypeError` that names the value object and the field. An instance of a `date` subclass that sets `__hash__ = None` is one such value. The cause of the error is the original `TypeError`. For a nested value object, the cause is the error of the inner value object, and the original `TypeError` is the cause of that error.

A field of another type adds a constant to the hash and raises nothing, even when it holds an unhashable value. Examples are a `list`, a `dict` and a `str` with `choices` that accepts no `None`.

### Value Objects are often used for descriptive purposes.

Value objects are ideal for representing descriptive aspects of the domain, such as measurements, monetary values, or other concepts that are defined by their values.

### Value Objects enforce business rules.

Value objects can encapsulate business rules and constraints related to their attributes. They ensure that the values they hold are always valid and consistent.

### Value Objects are nested within entities.

Value objects are enclosed within [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) and [entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) to represent complex attributes.

### Value Objects are persisted with entities.

Value objects are typically persisted as part of the [entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) or [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) they belong to. Protean persists value objects implicitly through the enclosing entity or aggregate.

When an entity is persisted, any value objects it contains are also persisted. This ensures that the complete state of the entity, including its descriptive attributes, is stored.

### Value Objects can be composed of Value Objects.

Value objects can be composed to form complex types, but they do not have independent identity and are always part of entities or aggregates.

### Value Objects support functional updates.

Since value objects are immutable, they provide a `replace()` method to create a new instance with selected fields changed, the functional equivalent of mutation. Invariants are re-validated on the new instance.

### Value Objects can carry entity data.

A command or an event holds a value object in place of an entity. You write the value object with the entity's fields that the message carries. `Entity.from_value_object()` converts the value object back into an entity instance.

### Value Objects do not reference entities.

Value objects should not hold references to entities. They are self-contained and defined solely by their attributes.

______________________________________________________________________

## Next steps

For practical details on defining and using value objects in Protean, see the guide:

- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Defining value objects, embedding them in aggregates, enforcing rules across fields and replacing fields.

Not sure whether your concept should be a value object, entity, or aggregate?

- [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): Decision guide with checklists and flowcharts.

For design guidance:

- [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md): When and why to wrap raw types in domain-specific value objects.

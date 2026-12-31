# Basic Validations

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to restrict the values of a field with its type, with a limit and with a
validator of your own. To learn when Protean runs these checks, see
[The Always-Valid Domain](../../concepts/philosophy/always-valid.md).

## Restrict a field by its type

Annotate the field with the type it holds. Use `Literal` or an `Enum` to accept only
a fixed set of values:

```python hl_lines="20-23"
--8<-- "guides/domain-behavior/003/domain.py:full"
```

Protean converts a value that fits the type, such as `"1234"` for an `int` field. Any
other value raises `ValidationError`, which lists every field that failed:

```shell hl_lines="2 3"
In [3]: account = Account(
   ...:     account_number="A1234",
   ...:     account_type="CHECKING",
   ...:     balance=50)
...
ValidationError: {
    'account_number': ['Input should be a valid integer, unable to parse string as an integer'],
    'account_type': ["Input should be 'SAVINGS' or 'CURRENT'"]
}
```

An assignment is checked too:

```shell
In [1]: account = Account(account_number=1234, account_type="SAVINGS", balance=500.0)

In [2]: account.account_type = "CHECKING"
...
ValidationError: {'account_type': ["Input should be 'SAVINGS' or 'CURRENT'"]}
```

A field with no default is required:

```shell hl_lines="5"
In [5]: account = Account(
   ...:     account_type="SAVINGS",
   ...:     balance=50)
...
ValidationError: {'account_number': ['is required']}
```

[Field arguments](../../reference/fields/arguments.md) lists every option of
`field()`, such as `unique=True`. [Fields](../../reference/fields/index.md) lists the
types.

## Set a length or value limit

Pass `min_length` and `max_length` to `field()` for text. Pass `min_value` and
`max_value` for a number:

```python hl_lines="8-9"
--8<-- "guides/domain-behavior/004/domain.py:full"
```

A value outside the limits raises `ValidationError`:

```shell
In [1]: Person(name="Ho", age=200)
...
ValidationError: {'name': ['String should have at least 3 characters'], 'age': ['Input should be less than or equal to 120']}
```

## Write a validator

Write a class whose `__call__` takes the value and raises `ValueError` when the value
is wrong. Pass an instance in the `validators` list:

```python hl_lines="18-19 24"
--8<-- "guides/domain-behavior/005/domain.py:full"
```

Protean raises a `ValidationError` with your message under the field name:

```shell
In [1]: Person(name="John", email="john.doe@gmail.com")
Out[1]: <Person: Person object (id: 659fa079-f93c-4a6d-9b16-19af02ec86ef)>

In [2]: Person(name="Jane", email="jane.doe@.gmail.com")
...
ValidationError: {'email': ['Invalid Email Address - jane.doe@.gmail.com']}
```

To give the failure an error code or several messages, raise `ValidationError` from
`protean.exceptions` in the validator. The
[`validators` reference](../../reference/fields/arguments.md#validators) says how
Protean runs several validators, and
[Error shape](../../reference/fields/arguments.md#error-shape) lists the form of each
error.

When several aggregates need the same rule, such as a valid email address, write a
[value object](../domain-definition/value-objects.md) with an invariant.
[Validation Layering](../../patterns/validation-layering.md) helps you choose the
place for a rule.

---

!!! seealso "See also"
    **Background:** [The Always-Valid Domain](../../concepts/philosophy/always-valid.md): The complete story of how Protean's four validation layers work together to guarantee your domain objects are never invalid.

    **Concept overview:** [Invariants](../../concepts/foundations/invariants.md): The foundational concept of keeping domain objects always valid.

    **Related guides:**

    - [Invariants](invariants.md): Business rules that enforce cross-field consistency (Layers 2-3).
    - [Aggregate Mutation](aggregate-mutation.md): How state changes trigger validation.

    **Patterns:** [Validation Layering](../../patterns/validation-layering.md): Choosing the right validation layer for each kind of rule.

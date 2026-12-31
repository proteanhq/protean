# Basic Validations

DDD CQRS ES

Here is how to restrict the values of a field with its type, with a limit and with a validator of your own. To learn when Protean runs these checks, see [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md).

## Restrict a field by its type

Annotate the field with the type it holds. Use `Literal` or an `Enum` to accept only a fixed set of values:

```
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class AccountType(Enum):
    SAVINGS = "SAVINGS"
    CURRENT = "CURRENT"


class Account(Aggregate):
    account_number: int = field(unique=True)
    account_type: AccountType
    balance: float = 0.0
    opened_at: datetime = field(default_factory=utc_now)
```

Protean converts a value that fits the type, such as `"1234"` for an `int` field. Any other value raises `ValidationError`, which lists every field that failed:

```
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

```
In [1]: account = Account(account_number=1234, account_type="SAVINGS", balance=500.0)

In [2]: account.account_type = "CHECKING"
...
ValidationError: {'account_type': ["Input should be 'SAVINGS' or 'CURRENT'"]}
```

A field with no default is required:

```
In [5]: account = Account(
   ...:     account_type="SAVINGS",
   ...:     balance=50)
...
ValidationError: {'account_number': ['is required']}
```

[Field arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md) lists every option of `field()`, such as `unique=True`. [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md) lists the types.

## Set a length or value limit

Pass `min_length` and `max_length` to `field()` for text. Pass `min_value` and `max_value` for a number:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=3, max_length=50)
    age: int = field(min_value=0, max_value=120)
```

A value outside the limits raises `ValidationError`:

```
In [1]: Person(name="Ho", age=200)
...
ValidationError: {'name': ['String should have at least 3 characters'], 'age': ['Input should be less than or equal to 120']}
```

## Write a validator

Write a class whose `__call__` takes the value and raises `ValueError` when the value is wrong. Pass an instance in the `validators` list:

```
import re

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class EmailValidator:
    def __init__(self):
        self.error = "Invalid Email Address"

    def __call__(self, email):
        # Define the regular expression pattern for valid email addresses
        pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9]+\.[a-zA-Z]{2,}$"

        # Match the email with the pattern
        if not bool(re.match(pattern, email)):
            raise ValueError(f"{self.error} - {email}")


class Person(Aggregate):
    name: str = field(max_length=50)
    email: str = field(max_length=254, validators=[EmailValidator()])
```

Protean raises a `ValidationError` with your message under the field name:

```
In [1]: Person(name="John", email="john.doe@gmail.com")
Out[1]: <Person: Person object (id: 659fa079-f93c-4a6d-9b16-19af02ec86ef)>

In [2]: Person(name="Jane", email="jane.doe@.gmail.com")
...
ValidationError: {'email': ['Invalid Email Address - jane.doe@.gmail.com']}
```

To give the failure an error code or several messages, raise `ValidationError` from `protean.exceptions` in the validator. The [`validators` reference](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators) says how Protean runs several validators, and [Error shape](https://docs.proteanhq.com/dev/reference/fields/arguments/#error-shape) lists the form of each error.

When several aggregates need the same rule, such as a valid email address, write a [value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) with an invariant. [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md) helps you choose the place for a rule.

______________________________________________________________________

See also

**Background:** [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): The complete story of how Protean's four validation layers work together to guarantee your domain objects are never invalid.

**Concept overview:** [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): The foundational concept of keeping domain objects always valid.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that enforce cross-field consistency (Layers 2-3).
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): How state changes trigger validation.

**Patterns:** [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Choosing the right validation layer for each kind of rule.

# Basic Validations

DDD CQRS ES

A core DDD principle is that domain objects should be **always valid**. It should be impossible to construct or mutate an aggregate, entity, or value object into a state that violates its rules. Protean enforces this guarantee starting at the field level: every field declaration carries constraints that are checked automatically on construction and on every subsequent assignment.

Field-level validation is the **first layer** of a broader validation architecture. Protean organizes validation into four layers, each catching a different category of invalid state:

| Layer                          | What it validates                       | Where it lives                                                                                                                                                                                      |
| ------------------------------ | --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **1, Field constraints**       | Type, format, range, required           | Field declarations (this guide)                                                                                                                                                                     |
| **2, Value object invariants** | Concept-level rules (e.g. email format) | [`@invariant.post` on VOs](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md)                                                                                               |
| **3, Aggregate invariants**    | Business rules, cross-field consistency | [`@invariant` on aggregates](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md)                                                                                             |
| **4, Handler/service guards**  | Authorization, cross-aggregate checks   | [Command handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md), [domain services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md) |

Each layer trusts the lower-numbered layers and adds what they don't cover. This guide focuses on Layer 1, field constraints, built-in validators, and custom validators. For the complete picture, see the [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md) pattern.

## Field Restrictions

Field restrictions begin with the type of field chosen to represent an attribute.

```
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import DateTime, Float, Integer, String

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class AccountType(Enum):
    SAVINGS = "SAVINGS"
    CURRENT = "CURRENT"


class Account(Aggregate):
    account_number: Integer(required=True, unique=True)
    account_type: String(required=True, max_length=7, choices=AccountType)
    balance: Float(default=0.0)
    opened_at: DateTime(default=utc_now)
```

Violating any of these constraints will throw exceptions:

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

Protean runs these validations when you change an attribute too, not just during initialization, so the aggregate stays valid at all times.

```
In [1]: account = Account(account_number=1234, account_type="SAVINGS", balance=500.0)

In [2]: account.account_type = "CHECKING"
...
ValidationError: {'account_type': ["Input should be 'SAVINGS' or 'CURRENT'"]}
```

Every Protean field also has options that help constrain the field value. For example, we can specify that the field is mandatory with the `required` option and stores a unique value with the `unique` option.

The four options to constrain values are:

- **`required`**: Indicates if the field is required (must have a value). If `True`, the field is not allowed to be blank. The default is `False` for a field function such as `String()`. A plain annotation such as `code: str` is required.
- **`identifier`**: If True, the field is an identifier for the entity. These fields are `unique` and `required` by default. An identifier that Protean generates, such as an `Auto` field or an `Identifier` field with no default, is not required.
- **`unique`**: Indicates if the field values must be unique within the repository. If `True`, this field's value is validated to be unique among all entities of same category.
- **`choices`**: A set of allowed choices for the field value, supplied as an `Enum` or `list`.

Note

Note that some constraints, like uniqueness, will only be enforced when the element is persisted.

Since `Account.account_number` was declared `required` earlier, skipping it will throw an exception:

```
In [5]: account = Account(
   ...:     account_type="SAVINGS",
   ...:     balance=50)
...
ValidationError: {'account_number': ['is required']}
```

A full list of field types and their options is available in the [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md) section.

## In-built Validations

Many field classes in Protean come pre-equipped with basic validations, like length and value.

For example, `Integer` fields have `min_value` and `max_value` validators, while `String` fields have `min_length` and `max_length` validators. These validators are typically activated by supplying them as a parameter during field initialization.

```
from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, min_length=3, max_length=50)
    age: Integer(required=True, min_value=0, max_value=120)
```

Violating these constraints results in an immediate exception:

```
In [1]: Person(name="Ho", age=200)
...
ValidationError: {'name': ['String should have at least 3 characters'], 'age': ['Input should be less than or equal to 120']}
```

Protean turns these parameters into built-in validator instances from `protean.fields.validators`: `MinLengthValidator`, `MaxLengthValidator`, `MinValueValidator`, `MaxValueValidator`, and `RegexValidator`. You rarely need to use them directly, but they are available if you need to compose validators programmatically.

A full list of in-built validators is available in the [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md) section under each field.

## Custom Validators

You can also add validations at the field level by defining custom validators. A validator is any callable class that accepts a value and raises either `ValueError` or `ValidationError` (from `protean.exceptions`) if the value is invalid. Only a `ValidationError` carries error codes and dict messages. A `ValueError` gives its string as the message:

```
import re

from protean import Aggregate, Domain
from protean.fields import String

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
    name: String(required=True, max_length=50)
    email: String(required=True, max_length=254, validators=[EmailValidator()])
```

Now, an email address assigned to the field is validated with the custom regex pattern. Protean catches the validator's `ValueError` and raises a `ValidationError` that carries its message under the field name:

```
In [1]: Person(name="John", email="john.doe@gmail.com")
Out[1]: <Person: Person object (id: 659fa079-f93c-4a6d-9b16-19af02ec86ef)>

In [2]: Person(name="Jane", email="jane.doe@.gmail.com")
...
ValidationError: {'email': ['Invalid Email Address - jane.doe@.gmail.com']}
```

You can attach multiple validators to a single field with the `validators` list. Protean runs them in order. On a simple field such as `String` or `Integer`, the first failure stops evaluation and raises the error. On a `ValueObject`, `ValueObjectList` or `Reference` field, every validator runs, and the error holds the messages of each one that failed.

### Error shape

`e.messages` on the raised `ValidationError` is a plain `dict` that maps a key to a list of message strings, on every field kind. A validator that raises a string or a list of strings puts them under the field name. A validator that raises a dict has each of its keys joined to the field name with a dot, and a dict nested inside it, or inside a list, is joined the same way. An empty dict or list goes under the field name as its string form, so the field still fails. For a field named `address`:

| The validator raises                          | `e.messages`                    |
| --------------------------------------------- | ------------------------------- |
| `ValidationError("has x")`                    | `{'address': ['has x']}`        |
| `ValidationError(["m1", "m2"])`               | `{'address': ['m1', 'm2']}`     |
| `ValidationError({"code": ["a", "b"]})`       | `{'address.code': ['a', 'b']}`  |
| `ValidationError({"code": {"inner": ["m"]}})` | `{'address.code.inner': ['m']}` |

A code the validator passes, as in `ValidationError("has x", code="PRT-X")`, appears in `e.codes`. Each code appears once, however many validators raise it.

When several fields fail while an aggregate or an entity is constructed, the error lists every failing simple, `ValueObject`, `ValueObjectList` and `Reference` field. A keyword with a value object column name, such as `address_city`, appears in the same error with the message `Pass address=Address(...) instead`. An attribute assignment raises on the field being set, so the error holds that one field. An update through the repository's DAO assigns each value in turn and reports every failing field, with its codes.

A value object passed as a dict is built before the aggregate's own validators run. When one of the value object's own fields fails, the key joins the outer field's name and the inner field's name with a dot. A failing `city` on a value object passed to `address` gives `{'address.city': [...]}`. A dict passed to a `HasOne` association follows the same rule. The error keeps the codes that the nested object raised. When the nested object is the only failure, the error also keeps its location.

For more details on the `validators` field option and the `error_messages` option for customizing error text, see the [Common Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators) reference.

Note

For domain-concept validation (e.g. "an email must have a valid format"), consider using a [value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) with an invariant (Layer 2) instead of a field-level validator. Value objects are reusable across aggregates and make the concept explicit in your domain model. See [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md) for guidance on choosing the right layer.

## How It Works

A value object is immutable: an assignment after construction raises `IncorrectUsageError`. An aggregate or entity validates its fields at two points:

1. **On construction**: Protean validates all fields when the object is created. After field validation passes, any `@invariant.post` methods run.
1. **On attribute assignment**: Every `self.field = value` goes through `__setattr__`, which triggers field validation. If the value doesn't match the field's type or constraints, a `ValidationError` is raised immediately. The assignment never takes effect.

This means an aggregate can never hold an invalid field value, even momentarily. The "always valid" guarantee is enforced at the Python runtime level, not just at persistence time.

______________________________________________________________________

See also

**Background:** [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): The complete story of how Protean's four validation layers work together to guarantee your domain objects are never invalid.

**Concept overview:** [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): The foundational concept of keeping domain objects always valid.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that enforce cross-field consistency (Layers 2-3).
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): How state changes trigger validation.

**Patterns:** [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Choosing the right validation layer for each kind of rule.

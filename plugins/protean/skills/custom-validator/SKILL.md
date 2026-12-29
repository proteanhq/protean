---
name: custom-validator
description: Build custom field validators for Protean domain elements, the callable classes that validate individual field values. Covers format validation (email, phone, URL, SKU, credit card, etc.), using Protean's built-in RegexValidator, creating parameterized/configurable validators, composing multiple validators on a single field, and customizing error messages. Use when the user asks to "create a validator", "add custom validation", "validate email format", "validate phone number", "build a format checker", "add a regex validator", or needs single-field validation beyond built-in constraints (max_length, min_value, choices). Custom validators are callable classes attached to fields via the validators=[] parameter and raise ValidationError on invalid input.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
---

# Custom Validator

Custom validators are callable classes that validate individual field values. They are the mechanism for enforcing format rules, patterns, and domain-specific constraints on a single field, beyond what built-in field parameters (`max_length`, `min_value`, `choices`) provide.

## Basic structure

A custom validator is a callable class with `__call__` that raises `ValidationError` on invalid input:

```python
from protean.exceptions import ValidationError

class PhoneValidator:
    """Validates phone number format."""

    def __init__(self):
        self.error = "Invalid phone number format"

    def __call__(self, value):
        cleaned = value.replace("-", "").replace(" ", "").replace("(", "").replace(")", "")
        if not cleaned.startswith("+"):
            raise ValidationError(self.error)
        digits = cleaned[1:]
        if not digits.isdigit() or not (10 <= len(digits) <= 15):
            raise ValidationError(self.error)
```

Attach to a field with the `validators` parameter:

```python
class Phone(ValueObject):
    number: str = field(max_length=20, validators=[PhoneValidator()])
```

## Key rules

1. **Validators are callable classes**: Implement `__init__` and `__call__`. The `__call__` method receives the field value as its single argument.
2. **Raise `ValidationError` on failure**: Import from `protean.exceptions`. The error message string gets wrapped into `{field_name: [message]}` automatically. If the validator has an `error` attribute, that string is the message instead.
3. **Return nothing on success**: If the value is valid, return nothing.
4. **Validators run AFTER type casting**: The value passed to `__call__` is already of the annotated type: a `str` field passes a `str`, and an `int` field passes an `int`. A value object field passes the value object.
5. **Multiple validators are chained**: Use `validators=[V1(), V2()]`. They run in list order. On a field that holds no child entity, validation stops at the first failing validator, and the user sees one error for the field at a time. A child entity field runs its whole list of validators and adds a message for each failure.
6. **Validators are for single-field rules**: For cross-field validation, use `@invariant.post` instead (see [add-validation](../add-validation/SKILL.md)).
7. **Keep validators reusable**: Make them configurable via `__init__` parameters so they work across multiple fields and domain elements.

## Validation execution order

When a field value is set, Protean validates in this order:

1. **Empty check**: A field with no default and no value raises an error
2. **Type check**: The value must be of the annotated type, or convert to it
3. **Choices check**: The converted value must be in the `choices` list
4. **Built-in constraints**: `max_length`, `min_length`, `min_value`, `max_value`, and sanitization. A value that fails one of these never reaches the custom validators.
5. **Validators**: Validators in the `validators=[]` list run in order. Empty values (`None`, `""`, `[]`, `()`, `{}`) skip the validators, except that an empty list of child entities reaches them.

## Built-in validators

`protean.fields.validators` holds these validators. For each one, `field()` has an option that sets the same limit:

| Validator | `field()` option | Purpose |
|-----------|---------|---------|
| `MinLengthValidator(n)` | `field(min_length=n)` on a `str` | Minimum character count |
| `MaxLengthValidator(n)` | `field(max_length=n)` on a `str` | Maximum character count |
| `MinValueValidator(n)` | `field(min_value=n)` on a number | Minimum numeric value |
| `MaxValueValidator(n)` | `field(max_value=n)` on a number | Maximum numeric value |

Use the option. The validator is not needed in `validators=[]`.

## Using RegexValidator

For pattern-based validation, use Protean's built-in `RegexValidator`:

```python
from protean import ValueObject
from protean.fields.validators import RegexValidator


class ProductCode(ValueObject):
    code: str = field(
        max_length=10,
        validators=[
            RegexValidator(
                regex=r"^[A-Z]{3}-\d{4}$",
                message="Product code must be in format XXX-9999",
            )
        ],
    )
```

`RegexValidator` supports:
- `regex`: Pattern string or compiled regex
- `message`: Custom error message (default: "invalid value")
- `inverse_match`: If `True`, fails when pattern DOES match
- `flags`: Regex flags (only when `regex` is a string)

## Parameterized validators

Make validators configurable via constructor parameters:

```python
class AllowedDomainValidator:
    """Validates email belongs to allowed domains."""

    def __init__(self, allowed_domains):
        self.allowed_domains = allowed_domains
        self.error = f"Email must belong to one of: {', '.join(allowed_domains)}"

    def __call__(self, value):
        domain_part = value.split("@")[-1].lower()
        if domain_part not in self.allowed_domains:
            raise ValidationError(self.error)

# Reuse with different configurations
corporate_email: str | None = field(
    max_length=254,
    validators=[AllowedDomainValidator(["company.com", "corp.com"])],
    default=None,
)
partner_email: str | None = field(
    max_length=254,
    validators=[AllowedDomainValidator(["partner.org", "vendor.net"])],
    default=None,
)
```

## Composing multiple validators

Chain validators for layered validation. On a field that holds no child entity, validation stops at the first failing validator, so put the most basic check first:

```python
class ReservedWordValidator:
    """Rejects reserved words, ignoring case."""

    def __init__(self, reserved_words):
        self.reserved_words = [word.lower() for word in reserved_words]

    def __call__(self, value):
        if value.lower() in self.reserved_words:
            raise ValidationError(f"'{value}' is reserved and cannot be used")


class Username(ValueObject):
    value: str = field(
        min_length=3,
        max_length=30,
        validators=[
            RegexValidator(
                regex=r"^[a-zA-Z][a-zA-Z0-9_]*$",
                message="Username must start with a letter, only letters/digits/underscores",
            ),
            ReservedWordValidator(reserved_words=["admin", "root", "system"]),
        ],
    )
```

## Common mistakes

- **Raising `ValueError` instead of `ValidationError`**: Always raise `ValidationError` from `protean.exceptions`. A `ValueError` is also reported under the field name, but any other exception type, such as `TypeError`, propagates unhandled. See [anti-patterns](references/anti-patterns.md).

## Complete examples

- [Basic validators (phone, URL)](assets/custom_validator_basic/domain.py)
- [RegexValidator usage](assets/custom_validator_regex/domain.py)
- [Parameterized validators](assets/custom_validator_parameterized/domain.py)
- [Composing multiple validators](assets/custom_validator_composition/domain.py)

## Detailed references

- [Basic Validators](references/basic-validators.md): Building callable validator classes from scratch
- [Regex Validators](references/regex-validators.md): Using Protean's RegexValidator for pattern matching
- [Parameterized Validators](references/parameterized-validators.md): Configurable validators with constructor params
- [Composing Validators](references/composing-validators.md): Chaining validators and error message customization
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

## Related skills

- [value-object](../value-object/SKILL.md): Value objects often use custom validators
- [add-field](../add-field/SKILL.md): Adding fields with validation to domain elements
- [add-validation](../add-validation/SKILL.md): Choosing the right validation layer (field vs invariant vs guard)
- [aggregate](../aggregate/SKILL.md): Aggregates can use field validators too

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports

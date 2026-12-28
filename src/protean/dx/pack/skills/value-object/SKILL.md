---
name: value-object
description: Define a Protean value object, an immutable domain element without identity, defined by its attributes. Value objects represent descriptive concepts like Money, Email, Address, or Coordinates. Use when modeling concepts where identity doesn't matter, only the values do. Use when the user asks to "create a value object", "add a VO", "model money/email/address", or describes something that measures or describes (amounts, locations, contact info). Value objects are always embedded in aggregates or entities, never exist independently, and two instances with the same attributes are considered equal.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - VALUE_OBJECT_INVARIANT_FAILED
    - VALUE_OBJECT_ENTITY_MISMATCH
---

# Value Object

Value objects are immutable domain elements that represent descriptive concepts without identity. They are defined entirely by their attribute values: two value objects with the same attributes are considered equal, regardless of instance.

## Important context: Value vs Entity decision

A critical question: does this concept need identity?

**Example: Currency note**
- In most domains: Value Object (a $10 bill is a $10 bill)
- For a federal bank printing money: Entity (specific note with serial number matters)

**Key questions:**
- Does identity matter more than attributes?
- Can two instances with same attributes be swapped?
- Should it be immutable?

If identity matters → Use Entity or Aggregate instead.
If values matter → Use Value Object.

See [Deciding Between Elements](https://docs.proteanhq.com/concepts/building-blocks/choosing-element-types/) for comprehensive guidance.

## Basic structure

A value object is a class that subclasses `ValueObject`:

```python
from decimal import Decimal as D

from protean import Domain, ValueObject
from protean.fields import Decimal, String

domain = Domain()

class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)
```

Use the `Decimal` field for money, never `Float`. A float cannot hold most cents exactly. The field stores a standard-library `decimal.Decimal`, so do arithmetic on money with decimals too. Import the standard-library class under an alias (`from decimal import Decimal as D`) so it does not clash with the field of the same name.

## Key rules

1. **Value objects are immutable**: Cannot be changed once created
2. **Value objects have no identity**: Cannot use `identifier=True` or `unique=True`
3. **Equality is by attributes**: Two VOs with same values are equal
4. **Value objects are embedded**: Always part of aggregates or entities
5. **Value objects are self-contained**: Should not reference entities
6. **Replace, don't modify**: Create new instance to "change" a value object
7. **Can contain other value objects**: Nesting is allowed and encouraged
8. **Should encapsulate validation**: **All business validations should be codified as granular invariants** using `@invariant.post` (one rule per invariant)

## Defining value objects

### Simple value object

```python
class Balance(ValueObject):
    """Currency and amount with field-level validations."""
    currency: String(max_length=3, min_length=3, required=True)  # ISO code
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)  # No negative amounts
```

**Common field validation parameters**:
- **All fields**: `required`, `default`, `unique`, `choices`, `validators`
- **String**: `max_length`, `min_length`, `sanitize`
- **Integer/Float/Decimal**: `min_value`, `max_value`
- **Decimal**: `precision`, `scale`

### Value object with field-level validation

Use field validators for single-field data type validations:

```python
from protean import ValueObject
from protean.exceptions import ValidationError


class EmailValidator:
    def __init__(self):
        self.error = "Invalid email address"

    def __call__(self, value):
        if "@" not in value or value.startswith("@"):
            raise ValidationError(self.error)


class Email(ValueObject):
    address: String(
        max_length=254,
        required=True,
        validators=[EmailValidator()]
    )
```

**When to use field validators**: For single-field format validations (email format, phone format, etc.). For business rules involving multiple fields, use invariants instead.

### Value object with methods

```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def add(self, other: "Money") -> "Money":
        """Add two Money values, ensuring same currency."""
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        # Return NEW instance (immutability)
        return Money(
            currency=self.currency,
            amount=self.amount + other.amount
        )

    def multiply(self, factor: int | D) -> "Money":
        """Multiply money by a whole number or a decimal."""
        return Money(
            currency=self.currency,
            amount=self.amount * factor
        )
```

### Value object with invariants

Value objects only support `@invariant.post` (since they're immutable and created atomically). Invariants run automatically after initialization.

```python
from protean import Aggregate, Entity, ValueObject, invariant

class DateRange(ValueObject):
    start_date: String(required=True)
    end_date: String(required=True)

    @invariant.post
    def end_must_be_after_start(self):
        """End date must not come before start date."""
        if self.end_date < self.start_date:
            raise ValidationError(
                {"date_range": ["End date must be after start date"]}
            )


class Price(ValueObject):
    # Use field-level validation for data type constraints
    currency: String(max_length=3, min_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)  # No negative amounts

    @invariant.post
    def currency_must_be_valid_ISO_code(self):
        """Currency must be one of the supported ISO codes."""
        valid_currencies = ["USD", "EUR", "GBP", "JPY"]
        if self.currency not in valid_currencies:
            raise ValidationError(
                {"currency": [f"Currency must be one of {valid_currencies}"]}
            )
```

**Best practices for value object invariants**:
1. **Use descriptive names**: Clearly describe the business constraint
2. **Field parameter or invariant**: `amount > 0` → Use `Decimal(precision=19, scale=4, min_value=D("0.01"))` (field validation), not an invariant. `end_date > start_date` → Use `@invariant.post` (cross-field business rule)

## Embedding in aggregates and entities

### In aggregates

```python
from protean.fields import ValueObject as ValueObjectField

class Account(Aggregate):
    balance = ValueObjectField(Balance, required=True)
    account_number: String(required=True, max_length=20)
```

### In entities

```python
class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)

    @property
    def line_total(self) -> Money:
        """Calculate line total using Money's multiply method."""
        return self.unit_price.multiply(self.quantity)
```

### Multiple value objects

```python
class Address(ValueObject):
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)


class Order(Aggregate):
    order_number: String(required=True, identifier=True)
    shipping_address = ValueObjectField(Address, required=True)
    billing_address = ValueObjectField(Address)
    total = ValueObjectField(Money, required=True)
    discount = ValueObjectField(Money)  # Optional
```

## Initialization patterns

Building an aggregate needs an initialized domain and an active domain context. Pass a value object field as a whole `Balance` object: `Account(balance=Balance(currency="USD", amount=D("100.00")), account_number="ACC-12345")`.

A keyword named after a column, such as `balance_currency` or `balance_amount`, raises `ValidationError` instead. This holds for an aggregate, an entity, and a value object's own constructor alike. Read and change a value object only as an object: `account.balance.amount` to read, `account.balance = Balance(...)` to change, as the [example at the end of this page](#a-runnable-example) shows.

## Nested value objects

Value objects can contain other value objects:

```python
class Coordinates(ValueObject):
    latitude: Float(required=True, min_value=-90.0, max_value=90.0)
    longitude: Float(required=True, min_value=-180.0, max_value=180.0)


class Address(ValueObject):
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)
    coordinates = ValueObjectField(Coordinates)  # Nested VO


# Pass the nested value object as an object
address = Address(
    street="123 Broadway",
    city="New York",
    state="NY",
    postal_code="10012",
    country="USA",
    coordinates=Coordinates(latitude=40.7128, longitude=-74.0060)
)
```

A value object's constructor takes only its own fields. `Address(coordinates_latitude=40.7128)` fails with "Extra inputs are not permitted". Build the inner value object first and pass it in.

A plain dict in a `ValueObject` field raises `ValidationError`, on construction and on assignment. When the data arrives as a nested dict, such as an API request body, call `from_dict` on the outer class: `Address.from_dict({"street": "123 Broadway", "coordinates": {"latitude": 40.7128, "longitude": -74.0060}, ...})`. `from_dict` builds the value object of each nested dict, at any depth. A dict that has an unknown key or lacks a required key raises `ValidationError`.

## Immutability

Value objects cannot be modified after creation:

```python
from protean.exceptions import IncorrectUsageError

balance = Balance(currency="USD", amount=D("100.00"))

try:
    balance.currency = "EUR"
except IncorrectUsageError:
    print("Value objects are immutable")

try:
    balance.amount = D("200.00")
except IncorrectUsageError:
    print("Value objects are immutable")
```

To "change" a value object, replace it entirely, as the [example at the end of this page](#a-runnable-example) does for `account.balance`.

Methods in value objects must return NEW instances, not modify self:

```python
m1 = Money(currency="USD", amount=D("100.00"))
m2 = Money(currency="USD", amount=D("50.00"))

# add() returns NEW Money instance
m3 = m1.add(m2)

# Originals unchanged
assert m1.amount == D("100.00")
assert m2.amount == D("50.00")
assert m3.amount == D("150.00")
```

## Equality

Two value objects with the same attribute values are equal:

```python
bal1 = Balance(currency="USD", amount=D("100.00"))
bal2 = Balance(currency="USD", amount=D("100.00"))
bal3 = Balance(currency="EUR", amount=D("100.00"))

assert bal1 == bal2  # same values
assert bal1 != bal3  # different currency
```

This is fundamentally different from entities, where identity matters:
- **Value Object**: Same values → Equal
- **Entity**: Same ID → Equal (even if other attributes differ)

## A runnable example

Every class on this page is declared above. Initialize the domain. Build an `Account` with a complete `Balance` object, then replace `balance`:

```python
domain.init()

with domain.domain_context():
    account = Account(
        balance=Balance(currency="USD", amount=D("100.00")),
        account_number="ACC-12345"
    )

    account.balance = Balance(currency="USD", amount=D("200.00"))
```

## Common mistakes

- **Trying to modify value objects**: VOs are immutable. Replace the entire VO instead: `account.balance = Balance(currency="USD", amount=D("200.00"))`
- **Adding identity fields**: VOs cannot have fields marked `identifier=True` or `unique=True`; registering one raises `IncorrectUsageError`. A plain `Auto()` field is accepted, but it generates a new value per instance and breaks equality. Use Entity if you need identity.
- **Using primitives instead of VOs**: Use `total = ValueObjectField(Money)` instead of separate `total_amount`/`total_currency` fields.

See [Anti-patterns](references/anti-patterns.md) for detailed examples of each mistake.

### Diagnostic reported by `check`

- `VALUE_OBJECT_ENTITY_MISMATCH`: a method converts the value object with `OrderItem.from_value_object(item)`, and the value object lacks a field of `OrderItem` or declares a different type or limit for one. The message names the field and the call. Declare the field on the value object with the entity's type and limits, such as `sku: str = field(max_length=20)` on both. The rule skips the `id` that Protean adds, an `auto()` field and a `timestamp()` field, among others. No declaration clears the finding on a `Reference`, `HasMany` or `HasOne` field, so suppress it there.

### Diagnostic raised at run time

This diagnostic depends on the values a value object is built from, so `check` cannot report it statically:

- `VALUE_OBJECT_INVARIANT_FAILED`: an `@invariant.post` on the value object did not hold when it was built, so construction raised a `ValidationError` carrying this code. It is the default code for a failed post-invariant; an invariant declared with `@invariant.post(code=...)` carries that code instead. Build the value object from values that satisfy its invariants, or catch the `ValidationError`. The messages on the error are the ones the invariant itself raised, keyed by field.

## Examples

- [Simple value object](assets/value_object_simple/domain.py): a minimal value object

## Detailed references

- [Value Objects with Validation](references/with-validation.md): Custom validators and validation patterns
- [Value Objects with Methods](references/with-methods.md): Adding business logic and operations
- [Value Objects with Invariants](references/with-invariants.md): Cross-field validation rules
- [Nested Value Objects](references/nested-value-objects.md): Composition and nesting patterns
- [Value Objects in Aggregates](references/in-aggregates.md): Using VOs in aggregates
- [Value Objects in Entities](references/in-entities.md): Using VOs in entities
- [Equality and Immutability](references/equality-and-immutability.md): Core concepts explained
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

## Related skills

- [aggregate](../aggregate/SKILL.md): Aggregates contain value objects
- [entity](../entity/SKILL.md): Entities contain value objects

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports

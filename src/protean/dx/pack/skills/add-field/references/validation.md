# Validation Strategies

The SKILL.md, step 4, picks the validation layer for a rule. This page holds the detail
for each layer.

## Field-Level Validation

### Built-in Field Parameters

`field()` takes `default`, `default_factory`, `unique`, `choices` and `validators` for a
simple type. A field with no default is required. The SKILL.md, step 3, shows each one.

### Type-Specific Parameters

**`str` validation**:
```python
# Length constraints
name: str | None = field(max_length=100, min_length=3, default=None)
description: str | None = None  # No length limit

# Opt in per field, or domain-wide via [field_defaults] sanitize. The default is off
user_input: str | None = field(max_length=100, sanitize=True, default=None)
```

### Custom Field Validators

For complex single-field validations, create custom validators:

```python
from protean import Aggregate
from protean.exceptions import ValidationError


class EmailDomainValidator:
    """Validate email belongs to specific domain."""

    def __init__(self, domain="example.com"):
        self.domain = domain
        self.message = f"Email must belong to {self.domain}"

    def __call__(self, value: str):
        if not value.endswith(f"@{self.domain}"):
            raise ValidationError(self.message)


class Employee(Aggregate):
    email: str = field(max_length=254, validators=[EmailDomainValidator("company.com")])
```

**Validator structure**:
1. Class with `__init__` for configuration
2. `__call__` method that takes the field value
3. Raises `ValidationError` on invalid data

**Multiple validators** run in the order you list them:
```python
from protean import Aggregate
from protean.fields.validators import RegexValidator


class Contractor(Aggregate):
    email: str = field(
        max_length=254,
        validators=[
            RegexValidator(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
            EmailDomainValidator("company.com"),
        ],
    )
```

See [../assets/add_field_with_custom_validator/domain.py](../assets/add_field_with_custom_validator/domain.py) for complete example.

## Invariants (Business Rules)

Use invariants for cross-field rules and state-dependent rules.

### Post Invariants

Post invariants check state AFTER changes:

```python
from datetime import date

from protean import Aggregate, invariant
from protean.exceptions import ValidationError


class DateRange(Aggregate):
    start_date: date
    end_date: date

    @invariant.post
    def end_date_must_be_after_start_date(self):
        """Granular business rule: date ordering.

        Checked after initialization and after any attribute changes.
        """
        if self.end_date < self.start_date:
            raise ValidationError({"_entity": ["End date must be after start date"]})
```

**When post invariants run**:
- After an aggregate is initialized
- When an entity joins its aggregate (an entity built on its own runs its field checks and status transitions only)
- After any attribute change on an aggregate, or on an entity that an aggregate holds (the aggregate root's invariants run too)
- At the end of a `with atomic_change(obj):` block, when you group several changes

`repository.add()` does not re-check them. A failed post invariant raises at the change and
rolls it back, so the object keeps the values it had before the change.

### Pre Invariants

Pre invariants check state BEFORE changes (not during initialization):

```python
from decimal import Decimal


class Account(Aggregate):
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="active")

    @invariant.pre
    def account_must_be_active(self):
        """Pre-check before allowing state changes.

        NOT checked during initialization, only before updates.
        """
        if self.status != "active":
            raise ValidationError({"status": ["Account is not active"]})

    def withdraw(self, amount: Decimal):
        self.balance -= amount  # Pre invariant checked before this
```

**When pre invariants run**:
- Before attribute changes on an aggregate (NOT during initialization)
- Before attribute changes on an entity, while an aggregate holds the entity
- At the start of a `with atomic_change(obj):` block, when you group several changes

### Best Practices for Invariants

1. **One rule per invariant**: Keep them granular
```python
# Good: One rule
@invariant.post
def balance_must_not_be_negative(self):
    if self.balance < 0:
        raise ValidationError({"balance": ["Balance cannot be negative"]})

# Good: Another single rule
@invariant.post
def balance_must_not_exceed_limit(self):
    if self.balance > self.max_balance:
        raise ValidationError({"_entity": ["Balance exceeds limit"]})

# Bad: Multiple rules in one invariant
@invariant.post
def balance_rules(self):
    if self.balance < 0:
        raise ValidationError({"balance": ["Balance cannot be negative"]})
    if self.balance > self.max_balance:
        raise ValidationError({"_entity": ["Balance exceeds limit"]})
```

2. **Name the rule**: `discount_cannot_exceed_total_price`, not `validate_discount`.

3. **Prefer post over pre**: Check the final state with `@invariant.post`. Use
   `@invariant.pre` only for a precondition on a change.

## Examples

### Example 1: Method Parameter Validation

```python
from decimal import Decimal


class Account(Aggregate):
    # Field constraint
    balance: Decimal = field(precision=19, scale=4, min_value=0, default=Decimal(0))

    def withdraw(self, amount: Decimal):
        """Withdraw money from account."""
        # Parameter validation in method
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > 10000:
            raise ValueError("Withdrawal exceeds daily limit")

        # Update state (the field rejects a negative balance)
        self.balance -= amount
```

## Common Validation Patterns

### Pattern 1: Price Validation

```python
from decimal import Decimal


class Product(Aggregate):
    # Field-level: positive price
    price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    # A Decimal too, because it feeds money arithmetic
    discount_percent: Decimal = field(
        precision=5, scale=2, min_value=0, max_value=100, default=Decimal(0)
    )

    @invariant.post
    def discounted_price_must_be_positive(self):
        """Cross-field: ensure discount doesn't make price negative."""
        discount_amount = self.price * (self.discount_percent / 100)
        final_price = self.price - discount_amount
        if final_price <= 0:
            raise ValidationError(
                {"_entity": ["Discount cannot reduce price to zero or below"]}
            )
```

### Pattern 2: Conditional Validation

```python
class Order(Aggregate):
    status: str | None = field(
        max_length=20, choices=["draft", "placed", "shipped", "delivered"], default=None
    )
    tracking_number: str | None = field(max_length=50, default=None)
    delivery_date: date | None = None

    @invariant.post
    def shipped_orders_must_have_tracking(self):
        """Conditional: shipped requires tracking."""
        if self.status in ["shipped", "delivered"] and not self.tracking_number:
            raise ValidationError(
                {"tracking_number": ["Shipped orders must have tracking number"]}
            )

    @invariant.post
    def delivered_orders_must_have_delivery_date(self):
        """Conditional: delivered requires date."""
        if self.status == "delivered" and not self.delivery_date:
            raise ValidationError(
                {"delivery_date": ["Delivered orders must have delivery date"]}
            )
```

## See Also

- [Field Types Guide](field-types.md): Available field types
- [Complete validator example](../assets/add_field_with_custom_validator/domain.py)
- [Protean documentation on validators](https://docs.proteanhq.com/reference/fields/arguments/#validators)

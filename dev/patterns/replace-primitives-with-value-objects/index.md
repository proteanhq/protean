# Replace Primitives with Value Objects

## The Problem

A developer models a `User` aggregate:

```
class User(Aggregate):
    user_id: str = auto(identifier=True)
    name: str
    email: str
    phone: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    balance_amount: float = 0.0
    balance_currency: str = "USD"
```

This compiles, tests pass, and the application works, until it doesn't.

- A user signs up with `email="not-an-email"`. The system stores it, sends a welcome email, and the email bounces. The bounce handler crashes because it expected a valid email address.
- A financial report sums `balance_amount` across users in different currencies. The result is meaningless: you can't add USD and EUR. But the code cannot detect the mismatch, because `balance_amount` is a plain float.
- A test creates a user with `country="United States"`, another with `country="US"`, and a third with `country="usa"`. The query for US users misses two-thirds of them.
- The address is six independent fields. To validate that a complete address was provided, the handler checks each field individually. To pass an address between methods, it passes six parameters. To compare two addresses, it compares six fields.

These problems share a root cause: **primitive obsession**, using basic types (strings, integers, floats) to represent domain concepts that have structure, rules, and meaning beyond the primitive type's capabilities.

______________________________________________________________________

## The Pattern

Replace groups of related primitives and validated primitives with **value objects**, immutable domain objects that encapsulate their own validation rules, are defined by their attributes (not identity), and make invalid states unrepresentable.

```
Primitive obsession:
  email: str                               # Accepts any non-empty string
  balance_amount: float                    # Accepts any number
  balance_currency: str                    # Disconnected from amount

Value objects:
  email: Email                             # Only valid emails
  balance: Money                           # Amount + currency, always together
```

### When to Extract a Value Object

Apply these tests to identify primitives that should be value objects:

1. **Format rules exist**: If a string must match a pattern (email, phone, postal code, URL), it's a value object. The value object validates its own data, so no handler repeats the check.
1. **Multiple fields travel together**: If two or more fields are meaningless alone but meaningful together (amount + currency, latitude + longitude, street + city + state + postal code), they form a value object.
1. **The same validation is duplicated**: If you're checking `if '@' in email` in multiple places, the validation belongs in a value object, written once.
1. **Equality is by value, not identity**: Two email addresses "user@example.com" are the same regardless of which user they belong to. Two `Money(100, "USD")` instances are equal. These are value objects.
1. **Operations exist**: If you can add two of them, compare them, or transform them, the operation logic belongs in the value object. `Money` can be added (if currencies match). `DateRange` can check for overlaps.

______________________________________________________________________

## Applying the Pattern

### Email: Validated String

The simplest case, a string with format rules.

**Before: primitive**

```
from protean.exceptions import ValidationError


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: str

    @invariant.post
    def email_must_be_valid(self):
        if self.email and "@" not in self.email:
            raise ValidationError({"email": ["Invalid email address"]})
```

The validation is on the aggregate, but it's a concern of the email concept itself, not the user. Every aggregate that has an email field must duplicate this check.

**After: value object**

```
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=254)

    @invariant.post
    def must_be_valid_format(self):
        if not self.address or "@" not in self.address:
            raise ValidationError({"address": ["Must be a valid email address"]})

        local, _, domain_part = self.address.partition("@")
        if not local or not domain_part or "." not in domain_part:
            raise ValidationError({"address": ["Must be a valid email address"]})


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: Email
```

Now `Email` validates itself. Creating `Email(address="bad")` raises a `ValidationError`. The `User` aggregate doesn't need an email validation invariant. Any aggregate that uses `Email` gets validation automatically.

```
def sign_up_valid_user():
    # Valid
    return User(email=Email(address="user@example.com"))


def sign_up_invalid_user():
    # Invalid: raises ValidationError at Email construction
    return User(email=Email(address="not-an-email"))
```

### Money: Compound Value

Two fields that are meaningless apart.

**Before: disconnected primitives**

```
class Product(Aggregate):
    product_id: str = auto(identifier=True)
    name: str
    price_amount: float
    price_currency: str = field(max_length=3)
    cost_amount: float
    cost_currency: str = field(max_length=3)
```

Can you calculate margin? `price_amount - cost_amount`, but only if the currencies match. Nothing enforces that. The currency fields are just strings. You could set `price_currency="XYZ"` and the system would happily store it.

**After: value object with operations**

```
from protean.exceptions import ValidationError


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Amount cannot be negative"]})

    @invariant.post
    def currency_must_be_valid(self):
        valid_currencies = {"USD", "EUR", "GBP", "JPY", "CAD", "AUD"}
        if self.currency not in valid_currencies:
            raise ValidationError(
                {"currency": [f"Currency must be one of {valid_currencies}"]}
            )

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValidationError({"currency": ["Cannot add different currencies"]})
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def subtract(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValidationError(
                {"currency": ["Cannot subtract different currencies"]}
            )
        return Money(amount=self.amount - other.amount, currency=self.currency)

    def multiply(self, factor: float) -> "Money":
        return Money(amount=self.amount * factor, currency=self.currency)


class Product(Aggregate):
    product_id: str = auto(identifier=True)
    name: str
    price: Money
    cost: Money

    def margin(self) -> Money:
        return self.price.subtract(self.cost)
```

Now `Money` enforces its own rules: non-negative amounts, valid currencies, and same-currency arithmetic. The `Product` aggregate uses `Money` without worrying about currency mismatches:

```
def widget_margin():
    product = Product(
        name="Widget",
        price=Money(amount=29.99, currency="USD"),
        cost=Money(amount=12.50, currency="USD"),
    )

    margin = product.margin()  # Money(amount=17.49..., currency="USD")
    return margin


def mixed_currency_margin():
    # This raises ValidationError: "Cannot subtract different currencies"
    bad_product = Product(
        name="Widget",
        price=Money(amount=29.99, currency="USD"),
        cost=Money(amount=12.50, currency="EUR"),
    )
    bad_product.margin()
```

### Address: Multi-Field Group

Five fields that form a single concept.

**Before: flat primitives**

```
class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str
    shipping_street: str | None = None
    shipping_city: str | None = None
    shipping_state: str | None = None
    shipping_postal_code: str | None = None
    shipping_country: str | None = None
    billing_street: str | None = None
    billing_city: str | None = None
    billing_state: str | None = None
    billing_postal_code: str | None = None
    billing_country: str | None = None
```

Ten address fields on one aggregate. To add a "work address," you'd add five more. To validate that a complete address was provided, you check each field individually.

**After: value object**

```
from protean.exceptions import ValidationError


class Address(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str = field(max_length=2)

    @invariant.post
    def country_must_be_iso_code(self):
        if len(self.country) != 2 or not self.country.isalpha():
            raise ValidationError({"country": ["Country must be a 2-letter ISO code"]})


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str
    shipping_address: Address | None = None
    billing_address: Address | None = None
```

The ten address fields became two `Address` fields. To add a work address, you add one more field. The `Address` value object validates itself. You can't create a partial address with only a city and no street.

```
def register_customer():
    customer = Customer(
        name="Jane Smith",
        shipping_address=Address(
            street="123 Main St",
            city="Springfield",
            state="IL",
            postal_code="62701",
            country="US",
        ),
        billing_address=Address(
            street="456 Oak Ave",
            city="Chicago",
            state="IL",
            postal_code="60601",
            country="US",
        ),
    )
    return customer
```

### DateRange: Value Object with Behavior

A concept with operations beyond storage.

```
from protean.exceptions import ValidationError


class DateRange(ValueObject):
    start_date: datetime.date
    end_date: datetime.date

    @invariant.post
    def end_must_be_after_start(self):
        if self.end_date <= self.start_date:
            raise ValidationError({"end_date": ["End date must be after start date"]})

    def contains(self, date) -> bool:
        return self.start_date <= date <= self.end_date

    def overlaps(self, other: "DateRange") -> bool:
        return self.start_date <= other.end_date and other.start_date <= self.end_date

    def duration_days(self) -> int:
        return (self.end_date - self.start_date).days


class Campaign(Aggregate):
    campaign_id: str = auto(identifier=True)
    name: str
    active_period: DateRange

    def is_active_on(self, date) -> bool:
        return self.active_period.contains(date)
```

The `DateRange` value object knows how to check containment, overlap, and duration. Without it, these operations would be scattered across handlers and utility functions.

______________________________________________________________________

## How Protean Supports This

The value objects guide and concept page show each mechanic:

- [Embedding value objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#embedding-value-objects): Hold a value object in an aggregate or entity.
- [Immutability](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/#value-objects-are-immutable): What happens when code assigns to a field after construction.
- [Replacing fields](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#replacing-fields): Build a changed copy.
- [Identity](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/#value-objects-have-no-identity): Why an identifier field is refused.
- [Equality](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/#value-objects-are-defined-by-their-attributes): How two value objects compare.
- [Invariants](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#invariants): Rules that a value object checks at construction.

______________________________________________________________________

## The Validation Shift

When you introduce value objects, you move the format validation from the aggregate to the value object:

**Before: validation on the aggregate**

```
from protean.exceptions import ValidationError


class User(Aggregate):
    email: str
    phone: str | None = None

    @invariant.post
    def email_must_be_valid(self):
        # Email validation on the User aggregate
        if self.email and "@" not in self.email:
            raise ValidationError({"email": ["Invalid email"]})

    @invariant.post
    def phone_must_be_valid(self):
        # Phone validation on the User aggregate
        if self.phone and not self.phone.replace("+", "").replace("-", "").isdigit():
            raise ValidationError({"phone": ["Invalid phone number"]})
```

**After: validation on the value objects**

```
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=254)

    @invariant.post
    def must_be_valid(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email"]})


class Phone(ValueObject):
    number: str = field(max_length=20)

    @invariant.post
    def must_be_valid(self):
        digits = self.number.replace("+", "").replace("-", "").replace(" ", "")
        if not digits.isdigit():
            raise ValidationError({"number": ["Invalid phone number"]})


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: Email
    phone: Phone | None = None
    # No email or phone validation invariants needed on User
```

The aggregate's invariants now focus on **business rules**, things like "a user must have a verified email before they can place orders." Format validation is the value object's responsibility.

______________________________________________________________________

## Nested Value Objects

Value objects can contain other value objects:

```
from protean.exceptions import ValidationError


class GeoLocation(ValueObject):
    latitude: float
    longitude: float

    @invariant.post
    def coordinates_must_be_valid(self):
        if not (-90 <= self.latitude <= 90):
            raise ValidationError({"latitude": ["Latitude must be between -90 and 90"]})
        if not (-180 <= self.longitude <= 180):
            raise ValidationError(
                {"longitude": ["Longitude must be between -180 and 180"]}
            )


class Address(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str = field(max_length=2)
    location: GeoLocation | None = None  # Optional geo coordinates
```

An `Address` can optionally include a `GeoLocation`. Both are value objects, both are immutable, and both validate themselves.

______________________________________________________________________

## Common Value Objects by Domain

### Universal Value Objects

These appear in nearly every domain:

| Value Object | Fields                                    | Validation                   |
| ------------ | ----------------------------------------- | ---------------------------- |
| `Email`      | address                                   | Format, max length           |
| `Phone`      | number, country_code                      | Format, valid prefix         |
| `Money`      | amount, currency                          | Non-negative, valid currency |
| `Address`    | street, city, state, postal_code, country | Required fields, ISO country |
| `DateRange`  | start_date, end_date                      | End after start              |
| `Percentage` | value                                     | Between 0 and 100            |
| `URL`        | value                                     | Valid URL format             |

### Domain-Specific Value Objects

These emerge from your specific domain:

| Domain     | Value Object     | Fields                   | Validation                   |
| ---------- | ---------------- | ------------------------ | ---------------------------- |
| E-commerce | `SKU`            | code                     | Format, uniqueness pattern   |
| E-commerce | `Weight`         | value, unit              | Positive, valid unit         |
| Finance    | `IBAN`           | value                    | Checksum, country format     |
| Healthcare | `BloodPressure`  | systolic, diastolic      | Ranges, systolic > diastolic |
| Logistics  | `TrackingNumber` | carrier, number          | Carrier-specific format      |
| HR         | `Salary`         | amount, currency, period | Non-negative, valid period   |

______________________________________________________________________

## When Not to Use Value Objects

### Truly Simple Strings

Not every string needs to be a value object. A `name` field with no format rules, no operations, and no composition is fine as a `str`. Apply the extraction tests from the beginning of this pattern. If none of them apply, keep the primitive.

### Performance-Critical Paths

Value objects add a small overhead: object construction, invariant checking, and the wrapper object itself. In hot paths processing millions of records per second, this overhead might matter. Profile before optimizing, because in most applications the overhead is negligible compared to database and network latency.

### Fields That Are Truly Independent

If two fields happen to appear together but don't have a conceptual relationship, don't force them into a value object. `created_at` and `updated_at` often appear together, but they are two independent timestamps.

______________________________________________________________________

## Anti-Patterns

### Wrapping Without Validating

```
# fragment
# Anti-pattern: value object that adds no value
class Name(ValueObject):
    value: str
    # No validation, no operations, no composition
```

This adds complexity without benefit. A plain `str` field is simpler and equally correct. Value objects earn their keep through validation, operations, or composition.

### Mutable State Through Backdoors

```
# fragment
# Anti-pattern: trying to work around immutability
email = Email(address="old@example.com")
object.__setattr__(email, "address", "new@example.com")  # Don't do this
```

Protean enforces immutability through `__setattr__`. Bypassing it breaks the value object's guarantees. Replace the entire value object instead.

### Value Objects with Identity

If a concept has identity (meaning two instances with the same attributes can be different), it's an entity. A `BankAccount` with a balance of $100 is not the same as another `BankAccount` with $100. They have different identities. Use an entity or aggregate instead.

______________________________________________________________________

## Summary

| Aspect         | Primitive Fields                        | Value Objects             |
| -------------- | --------------------------------------- | ------------------------- |
| Validation     | Duplicated in each aggregate            | Defined once in the VO    |
| Invalid states | Possible (`email="bad"`)                | Prevented at construction |
| Related fields | Scattered (`amount` + `currency`)       | Grouped (`Money`)         |
| Operations     | Utility functions                       | Methods on the VO         |
| Equality       | N/A                                     | By attribute values       |
| Immutability   | Not enforced                            | Enforced by Protean       |
| Reusability    | Copy-paste validation                   | Share the VO class        |
| Readability    | `shipping_street`, `shipping_city`, ... | `shipping_address`        |

If a primitive value has format rules, composition, or operations, it's a value object. Extract it, validate it once, and let the type system enforce your domain rules.

______________________________________________________________________

Related reading

**Concepts:**

- [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md): Immutable descriptive objects without identity.

**Guides:**

- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Defining, embedding, and validating value objects.
- [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md): Field types and configuration options.

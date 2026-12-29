# Commands with Value Objects

A command can carry a value object, such as `Money` or `Address`, in a field annotated with the value object class. The same value object class can be used in commands, events and aggregates.

## Code

The complete implementation is in [assets/command_with_value_object/domain.py](../assets/command_with_value_object/domain.py).

## Common Value Objects in Commands

The commands on this page belong to these aggregates:

```python
class Order(Aggregate):
    customer_id: str = field(max_length=36)

class Customer(Aggregate):
    name: str = field(max_length=100)

class User(Aggregate):
    email: str = field(max_length=254)
```

### Money

```python
from decimal import Decimal

from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    total: Money
```

### Address

```python
class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)

class UpdateCustomerAddress(Command, part_of="Customer"):
    customer_id: str
    new_address: Address
```

## Multiple Value Objects in One Command

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)

    # Multiple value objects
    total: Money
    shipping_address: Address
    billing_address: Address | None = None  # Optional
```

## Value Objects vs Simple Fields

Use a value object when several attributes form one concept (`Money` has an amount and a currency), when the data needs its own validation, or when the concept is reused. Use a simple field for a single value used by one command:

```python
class ChangeUserEmail(Command, part_of="User"):
    user_id: str
    new_email: str = field(max_length=254)  # Just a string
```

## Related

- [Command Validation](./command-validation.md): Validation on command fields
- [Anti-patterns](./anti-patterns.md): Common mistakes
- `value-object`: Detailed value object patterns

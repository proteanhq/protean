# Commands with Value Objects

A command can carry a value object, such as `Money` or `Address`, through a `ValueObject()` field. The same value object class can be used in commands, events and aggregates.

## Code

The complete implementation is in [assets/command_with_value_object/domain.py](../assets/command_with_value_object/domain.py).

## Common Value Objects in Commands

The commands on this page belong to these aggregates:

```python
class Order(Aggregate):
    customer_id: String(required=True)

class Customer(Aggregate):
    name: String(required=True)

class User(Aggregate):
    email: String(required=True)
```

### Money

```python
from protean.fields import ValueObject as ValueObjectField

class Money(ValueObject):
    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, default="USD")

class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total = ValueObjectField(Money, required=True)
```

### Address

```python
class Address(ValueObject):
    street: String(required=True, max_length=200)
    city: String(required=True, max_length=100)
    state: String(max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)

class UpdateCustomerAddress(Command, part_of="Customer"):
    customer_id: Identifier(required=True)
    new_address = ValueObjectField(Address, required=True)
```

## Multiple Value Objects in One Command

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: String(required=True)

    # Multiple value objects
    total = ValueObjectField(Money, required=True)
    shipping_address = ValueObjectField(Address, required=True)
    billing_address = ValueObjectField(Address)  # Optional
```

## Value Objects vs Simple Fields

Use a value object when several attributes form one concept (`Money` has an amount and a currency), when the data needs its own validation, or when the concept is reused. Use a simple field for a single value used by one command:

```python
class ChangeUserEmail(Command, part_of="User"):
    user_id: Identifier(required=True)
    new_email: String(required=True)  # Just a string
```

## Related

- [Command Validation](./command-validation.md): Validation on command fields
- [Anti-patterns](./anti-patterns.md): Common mistakes
- `value-object`: Detailed value object patterns

# Command Inheritance

An abstract base command holds fields that several commands share, such as audit fields (`performed_by`) or a common `entity_id`. Concrete commands extend it and add their own fields.

## Code

The complete implementation is in [assets/command_inheritance/domain.py](../assets/command_inheritance/domain.py).

## Defining Abstract Commands

The examples on this page are commands for these two aggregates:

```python
from decimal import Decimal


class Product(Aggregate):
    name: str = field(max_length=200)
    price: Decimal = field(precision=19, scale=4)

class Customer(Aggregate):
    name: str = field(max_length=100)
    active: bool = True
```

```python
class AbstractEntityCommand(Command, abstract=True):
    """Abstract base - defines common fields."""
    entity_id: str
    reason: str | None = field(max_length=500, default=None)
```

## Extending Abstract Commands

```python
class CreateProduct(AbstractEntityCommand, part_of="Product"):
    """Inherits entity_id and reason, adds own fields."""
    name: str = field(max_length=200)
    price: Decimal = field(precision=19, scale=4)
    category: str | None = field(max_length=100, default=None)
```

The concrete `CreateProduct` command has fields: `entity_id`, `reason`, `name`, `price`, `category`.

## Multi-Level Inheritance

```python
class AbstractAuditedCommand(Command, abstract=True):
    performed_by: str = field(max_length=100)

class AbstractCustomerCommand(AbstractAuditedCommand, abstract=True):
    customer_id: str

class DeactivateCustomer(AbstractCustomerCommand, part_of="Customer"):
    deactivation_reason: str = field(max_length=500)
```

`DeactivateCustomer` has fields: `performed_by`, `customer_id`, `deactivation_reason`.

## When to Use Inheritance

Use a base command when many commands share the same fields, such as audit info. When only one or two commands would share it, repeat the fields instead.

## Inheritance Rules

1. Abstract commands pass `abstract=True` as a class keyword
2. Abstract commands do NOT specify `part_of`
3. Concrete commands MUST specify `part_of`
4. Fields are inherited from all ancestors
5. Concrete commands can override inherited field definitions
6. Abstract commands cannot be instantiated: creating one raises `NotSupportedError`. Build and submit a concrete subclass.

## Related

- [Command Validation](./command-validation.md): Inherited fields are validated too
- [Anti-patterns](./anti-patterns.md): Over-engineering inheritance hierarchies

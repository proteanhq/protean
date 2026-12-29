# Projection Field Type Restrictions

## Why no entities or aggregates?

A projection is read without joins and must not depend on other domain elements at query time. It is rebuilt from events, so it needs no relational integrity. Simple types and value objects (stored in one column per inner field) map directly to database columns and cache entries.

## Allowed field types

SKILL.md's "Supported field types" section lists them.

## Disallowed field types

### A field that names an aggregate

```python
# fragment
# This raises IncorrectUsageError at class definition time
# Role is an aggregate
class UserRoleView(Projection):
    user_id: str = field(identifier=True, max_length=36)
    role: Role | None = None  # NOT ALLOWED
```

Error: ``Field `role` of `UserRoleView` names the aggregate `Role`. A projection holds no entity or aggregate. Declare a value object with the fields `UserRoleView.role` needs, and use it as the type.``

### A field that names an entity

```python
# fragment
# This raises IncorrectUsageError at class definition time
# Role is an entity
class UserRoleView(Projection):
    user_id: str = field(identifier=True, max_length=36)
    role: Role | None = None  # NOT ALLOWED
```

Error: ``Field `role` of `UserRoleView` names the entity `Role`. A projection holds no entity or aggregate. Declare a value object with the fields `UserRoleView.role` needs, and use it as the type.``

## How to flatten complex data

### Before (aggregate with complex types)
```python
from decimal import Decimal

from protean.fields import auto, field


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=254, default=None)


class OrderItem(Entity, part_of="Order"):
    product_id: str | None = None
    price: Decimal | None = field(precision=19, scale=4, default=None)


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip: str | None = field(max_length=100, default=None)


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    items: list[OrderItem] = field(default_factory=list)
    shipping_address: Address | None = None
```

### After (projection with flattened fields)
```python
class OrderView(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    customer_email: str | None = field(max_length=254, default=None)
    item_count: int | None = None
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    shipping_street: str | None = field(max_length=100, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_zip: str | None = field(max_length=100, default=None)
```

The projector is responsible for flattening the event data into the projection fields.

The address could also stay a value object in the projection, because projections accept value objects:

```python
class OrderShippingView(Projection):
    order_id: str = field(identifier=True, max_length=36)
    shipping_address: Address | None = None
```

## Validation timing

Field types are checked at **class definition time**, in `__init_subclass__`. A `Projection` subclass that names an entity or an aggregate raises `IncorrectUsageError` there, before any registration with the domain. A quoted name that is not defined yet raises at `domain.init()`.

## Complete example

The `projection_field_validation` assets run each restriction as its own domain: [a value object field](../assets/projection_field_validation/value_object_field/domain.py), [a field that names an aggregate](../assets/projection_field_validation/reference_field/domain.py) and [a field that names an entity](../assets/projection_field_validation/has_one_field/domain.py).

## Related

- [Basic Projection](basic-projection.md): Defining projections
- [Anti-patterns](anti-patterns.md): Common mistakes

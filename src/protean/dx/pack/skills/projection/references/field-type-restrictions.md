# Projection Field Type Restrictions

## Why no References or Associations?

A projection is read without joins and must not depend on other domain elements at query time. It is rebuilt from events, so it needs no relational integrity. Basic types and value objects (stored in one column per inner field) map directly to database columns and cache entries.

## Allowed field types

SKILL.md's "Supported field types" section lists them.

## Disallowed field types

### Reference fields

```python
# fragment
# This raises IncorrectUsageError at class definition time
class UserView(Projection):
    user_id: Identifier(identifier=True)
    role = Reference(Role)  # NOT ALLOWED
```

Error: `` "Field `role` of `UserView` is a `Reference` field of `Role`. A projection holds no entity or aggregate. Declare a value object with the fields `UserView.role` needs, and use it as the type." ``

### Association fields

```python
# fragment
# This raises IncorrectUsageError at class definition time
class UserView(Projection):
    user_id: Identifier(identifier=True)
    role = HasOne(Role)  # NOT ALLOWED
```

Error: `` "Field `role` of `UserView` is a `HasOne` field of `Role`. A projection holds no entity or aggregate. Declare a value object with the fields `UserView.role` needs, and use it as the type." ``

## How to flatten complex data

### Before (aggregate with complex types)
```python
from protean.fields import ValueObject as ValueObjectField

class Customer(Aggregate):
    name: String()
    email: String()


class OrderItem(Entity, part_of="Order"):
    product_id: Identifier()
    price: Decimal(precision=19, scale=4)


class Address(ValueObject):
    street: String()
    city: String()
    zip: String()


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer = Reference(Customer)
    items = HasMany(OrderItem)
    shipping_address = ValueObjectField(Address)
```

### After (projection with flattened fields)
```python
class OrderView(Projection):
    order_id: Identifier(identifier=True)
    customer_name: String()
    customer_email: String()
    item_count: Integer()
    total_amount: Decimal(precision=19, scale=4)
    shipping_street: String()
    shipping_city: String()
    shipping_zip: String()
```

The projector is responsible for flattening the event data into the projection fields.

The address could also stay a value object in the projection, because projections accept `ValueObject` fields:

```python
class OrderShippingView(Projection):
    order_id: Identifier(identifier=True)
    shipping_address = ValueObjectField(Address)
```

## Validation timing

Field types are checked at **class definition time**, in `__init_subclass__`. A `Projection` subclass with a `Reference` raises as soon as the class body runs, before any registration with the domain.

## Complete example

The `projection_field_validation` assets run each restriction as its own domain: [a value object field](../assets/projection_field_validation/value_object_field/domain.py), [a `Reference` field](../assets/projection_field_validation/reference_field/domain.py), [a `HasOne` field](../assets/projection_field_validation/has_one_field/domain.py) and [a projection with no identifier](../assets/projection_field_validation/missing_identifier/domain.py).

## Related

- [Basic Projection](basic-projection.md): Defining projections
- [Anti-patterns](anti-patterns.md): Common mistakes

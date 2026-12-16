# The @use_case Decorator

The `@use_case` decorator marks a method on an application service as a use case entry point.

## Import

```python
from protean import use_case
```

## Responsibilities

### 1. UnitOfWork Wrapping

Every method decorated with `@use_case` is automatically enclosed in a `UnitOfWork` context:

- If the method completes successfully, the UoW **commits** all pending changes (aggregate mutations, event publications, persistence operations)
- If an exception is raised, the UoW **rolls back** all changes before re-raising the exception

[Unit of Work](unit-of-work.md) covers what commit and rollback mean on each provider.

```python
from protean import Aggregate, ApplicationService
from protean.fields import Identifier, String

class User(Aggregate):
    email: String(required=True)
    name: String()

class UserServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> Identifier:
        # Everything inside here runs within a UnitOfWork
        user = User(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.id
```

### 2. Execution Logging

The decorator logs each invocation at the INFO level:

```
INFO: Executing use case: register_user
```

### 3. Domain Context Check

The decorator checks for an active domain context before it opens the Unit of Work. Without one, the call raises ``ConfigurationError: Use case `UserServices.register_user` needs an active domain context, because it runs inside a Unit of Work.`` Call use cases after `domain.init()` and inside `with domain.domain_context():`. In tests, the `test_domain` fixture activates a context for you.

## Internal Implementation

```python
# fragment
def use_case(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        logger.info(f"Executing use case: {func.__name__}")
        if not has_domain_context():
            raise ConfigurationError(...)
        with UnitOfWork():
            return func(*args, **kwargs)
    setattr(wrapper, "_use_case", True)
    return wrapper
```

The `_use_case` attribute on the wrapper marks it as a use case method. The wrapper does not retry: a version conflict (`ExpectedVersionError`) reaches the caller after the rollback. `@handle` is the one that retries, on command handlers, event handlers, process managers and projectors alike.

## Important Notes

- Only `@use_case`-decorated methods get a Unit of Work. A helper method without the decorator gets none of its own
- A `with UnitOfWork():` inside a `@use_case` method joins the decorator's Unit of Work and adds nothing. A use case that calls another use case runs both in one transaction, for the same reason

## Example: Mixed Methods

```python
from protean import Aggregate, ApplicationService, ValueObject
from protean.fields import Integer, List, ValueObject as ValueObjectField
from protean.fields import ValueObject as ValueObjectField

class LineItem(ValueObject):
    sku: String(required=True)
    quantity: Integer(default=1)

class Order(Aggregate):
    customer_id: Identifier(required=True)
    items: List(content_type=ValueObjectField(LineItem))

    @classmethod
    def place(cls, customer_id, items):
        return cls(customer_id=customer_id, items=items)

class OrderServices(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id: str, items: list) -> Identifier:
        # Wrapped in UnitOfWork
        validated_items = self._validate_items(items)
        order = Order.place(customer_id=customer_id, items=validated_items)
        current_domain.repository_for(Order).add(order)
        return order.id

    def _validate_items(self, items):
        # NOT wrapped in UnitOfWork: plain helper
        return [item for item in items if item.quantity > 0]
```

Call it inside a domain context:

```python
domain.init()

with domain.domain_context():
    order_id = OrderServices().place_order(
        customer_id="c-1",
        items=[LineItem(sku="BOOK-1", quantity=2), LineItem(sku="PEN-1", quantity=0)],
    )
    order = current_domain.repository_for(Order).get(order_id)
    assert [item.sku for item in order.items] == ["BOOK-1"]
```

See [Simple Service](../assets/application_service_simple/domain.py) for a complete runnable example.

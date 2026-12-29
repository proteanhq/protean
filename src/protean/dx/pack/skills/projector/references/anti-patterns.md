# Projector Anti-Patterns

The examples on this page use this aggregate, event, and projection:

```python
from protean import Aggregate, Event, Projection, Projector
from protean.core.projector import on


class ProductAdded(Event, part_of="Product"):
    product_id: str
    name: str = field(max_length=100)
    stock_quantity: int

class Product(Aggregate):
    name: str = field(max_length=100)
    stock_quantity: int = 0

class ProductInventory(Projection):
    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    stock_quantity: int = 0
```

## 1. Missing projector_for

```python
# fragment
# Wrong! Projector must be associated with a projection
class MyProjector(Projector, aggregates=[Product]):
    pass
```

**Fix**: Specify `projector_for`:

```python
class MyProjector(Projector, projector_for=ProductInventory, aggregates=[Product]):
    pass
```

Protean raises ``IncorrectUsageError: Projector `MyProjector` needs to be associated with a Projection``.

## 2. Missing aggregates and stream_categories

```python
# fragment
# Wrong! No event source specified
class MyProjector(Projector, projector_for=ProductInventory):
    pass
```

**Fix**: Specify at least `aggregates` or `stream_categories`:

```python
class MyProjector(Projector, projector_for=ProductInventory, aggregates=[Product]):
    pass
```

Protean raises ``IncorrectUsageError: Projector `MyProjector` needs to be associated with at least one Aggregate or Stream Category``.

## 3. Projection not registered with domain

```python
# fragment
# Wrong! The projection class does not subclass Projection
class UnregisteredProjection:
    product_id: str = field(identifier=True, max_length=36)

class MyProjector(
    Projector,
    projector_for=UnregisteredProjection,
    aggregates=[Product],
):
    pass
```

**Fix**: Subclass `Projection`, so the domain registers the class at `init()`:

```python
class UnregisteredProjection(Projection):
    product_id: str = field(identifier=True, max_length=36)
```

Protean raises ``IncorrectUsageError: `UnregisteredProjection` is not a Projection, or is not registered in domain <name>``.

## 4. Holding an aggregate or an entity in a projection

```python
# fragment
# Wrong! A projection holds no entity and no aggregate
class OrderView(Projection):
    customer: Customer | None = None
    items: list[OrderItem] = field(default_factory=list)
```

**Fix**: Flatten related data into simple fields:

```python
from decimal import Decimal


class OrderView(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    customer_email: str | None = field(max_length=254, default=None)
    item_count: int | None = None
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_zip: str | None = field(max_length=100, default=None)
```

## 5. Business logic in projector methods

```python
# fragment
from decimal import Decimal


# Wrong! Projectors should not contain business logic
@on(OrderPlaced)
def on_order_placed(self, event):
    if event.total > 1000:
        # Business rule: apply discount for large orders
        event.total *= Decimal("0.9")
    ...
```

**Fix**: Keep business logic in aggregates. Projectors only transform and store data:

```python
# fragment
@on(OrderPlaced)
def on_order_placed(self, event):
    # Just project the data as-is
    summary = OrderSummary(
        order_id=event.order_id,
        total=event.total,  # Discount already applied by aggregate
    )
    domain.repository_for(OrderSummary).add(summary)
```

## 6. Decorating with non-Event classes

```python
# fragment
from protean import Projector
from protean.core.projector import on

class MyProjector(Projector, projector_for=ProductInventory, aggregates=[Product]):
    @on(SomeCommand)  # Wrong! Projectors handle events, not commands
    def on_some_command(self, event):
        ...
```

**Fix**: Only use `@on` with Event classes. Projectors respond to domain events.

Protean raises ``IncorrectUsageError: Projector method `on_some_command` in `MyProjector` is not associated with an event``.

## 7. Manually wrapping in UnitOfWork

```python
# fragment
@on(ProductAdded)
def on_product_added(self, event):
    with UnitOfWork():  # Unnecessary! Already implicit
        inventory = ProductInventory(...)
        domain.repository_for(ProductInventory).add(inventory)
```

**Fix**: Let the implicit UnitOfWork handle persistence:

```python
# fragment
@on(ProductAdded)
def on_product_added(self, event):
    inventory = ProductInventory(...)
    domain.repository_for(ProductInventory).add(inventory)
```

## Related

- [Single-Aggregate Projector](single-aggregate.md): Correct basic pattern
- [Cross-Aggregate Projector](cross-aggregate.md): Correct cross-aggregate pattern
- [Error Handling](error-handling.md): Error handling patterns

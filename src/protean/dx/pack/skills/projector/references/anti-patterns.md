# Projector Anti-Patterns

The examples on this page use this aggregate, event, and projection:

```python
from protean import Aggregate, Event, Projection, Projector
from protean.core.projector import on

class ProductAdded(Event, part_of="Product"):
    product_id: Identifier(required=True)
    name: String(required=True)
    stock_quantity: Integer(required=True)

class Product(Aggregate):
    name: String(required=True)
    stock_quantity: Integer(default=0)

class ProductInventory(Projection):
    product_id: Identifier(identifier=True, required=True)
    name: String(required=True)
    stock_quantity: Integer(default=0)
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
    product_id: Identifier(identifier=True)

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
    product_id: Identifier(identifier=True)
```

Protean raises ``IncorrectUsageError: `UnregisteredProjection` is not a Projection, or is not registered in domain <name>``.

## 4. Using References or Associations in projections

```python
# fragment
# Wrong! Projections reject References and Associations (HasOne/HasMany)
class OrderView(Projection):
    customer = Reference(Customer)
    items = HasMany(OrderItem)
```

**Fix**: Flatten related data into basic field types:

```python
class OrderView(Projection):
    order_id: Identifier(identifier=True)
    customer_name: String()
    customer_email: String()
    item_count: Integer()
    total_amount: Decimal(precision=19, scale=4)
    shipping_city: String()
    shipping_zip: String()
```

## 5. Business logic in projector methods

```python
# fragment
from decimal import Decimal as D

# Wrong! Projectors should not contain business logic
@on(OrderPlaced)
def on_order_placed(self, event):
    if event.total > 1000:
        # Business rule: apply discount for large orders
        event.total *= D("0.9")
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

# Default Repository

## Code

The complete implementation is in [assets/repository_default/domain.py](../assets/repository_default/domain.py).

## How It Works

### Accessing the Default Repository

The examples on this page use this aggregate:

```python
class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    total_amount: Decimal(precision=19, scale=4, default=0)

    def place(self, total_amount):
        self.total_amount = total_amount
        self.status = "placed"
```

Call `domain.repository_for(Order)` inside a domain context to get the repository.

Protean resolves this by:
1. Checking if a custom repository is registered for `Order`
2. If not, creating an `OrderRepository` class that subclasses `Repository`
3. Connecting it to the appropriate database provider

### The `add()` Method

The `add()` method:
- Checks if the aggregate is new or already persisted (via internal state tracking)
- For new aggregates: creates a new database record
- For existing aggregates: updates the existing record
- Automatically syncs child entities (HasMany/HasOne)
- Respects the active Unit of Work (if any)

### The `get()` Method

The `get()` method:
- Looks up the aggregate by its identifier field
- Returns the full aggregate with all child entities loaded
- Raises `ObjectNotFoundError` if no record matches

### Putting it together

```python
from decimal import Decimal as D

domain.init()

with domain.domain_context():
    repo = domain.repository_for(Order)

    order = Order(order_id="ORD-001", customer_id="CUST-123")
    repo.add(order)  # Creates the record

    order.place(total_amount=D("99.99"))
    repo.add(order)  # Updates the record (same method)

    order = domain.repository_for(Order).get("ORD-001")
```

## Related
- [Custom Queries](./custom-queries.md): When the default isn't enough
- [Unit of Work Integration](./unit-of-work.md): Transactional behavior
- [Anti-patterns](./anti-patterns.md): Common mistakes

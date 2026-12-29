# Basic Projection

## Defining a projection

```python
from datetime import datetime
from decimal import Decimal

from protean import Domain, Projection
from protean.fields import field

domain = Domain()

class ProductInventory(Projection):
    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    price: Decimal = field(precision=19, scale=4)
    stock_quantity: int = 0
    last_updated: datetime | None = None
```

## Identifier field

The identifier field serves as the primary key for the projection. It can be:

- **An id that the event carries** (most common):
  ```python
  product_id: str = field(identifier=True, max_length=36)
  ```

- **An id that Protean generates**:
  ```python
  id: str = auto(identifier=True)
  ```

Changing an identifier once set raises `InvalidOperationError`. `field(identifier=True)` generates no value, so omitting it fails validation with "is required".

## Projection properties

```python
domain.init()

with domain.domain_context():
    inventory = ProductInventory(
        product_id="123", name="Laptop", price=999.99, stock_quantity=50
    )
    inventory1 = ProductInventory(product_id="123", name="Laptop", price=999.99)
    inventory2 = ProductInventory(product_id="123", name="Laptop Pro", price=1299.99)

    # Convert to dictionary
    inventory.to_dict()
    # {'product_id': '123', 'name': 'Laptop', 'price': '999.99', 'stock_quantity': 50, 'last_updated': None}

    # String representation
    str(inventory)
    # "ProductInventory object ({'product_id': '123', ...})"

    # Equality (based on identity)
    inventory1 == inventory2  # True if same identifier value

    # Hashing (based on identity)
    hash(inventory)  # Based on identifier field value
```

## Complete example

See [projection_simple/domain.py](../assets/projection_simple/domain.py) for a complete, runnable example.

## Related

- [Configuration Options](configuration-options.md): Provider, cache, and other options
- [Persistence & Querying](persistence-querying.md): How to persist and query projections, and the `state_` flags
- [Field Type Restrictions](field-type-restrictions.md): Which types a projection holds
- `projector`: Projectors populate projections from domain events

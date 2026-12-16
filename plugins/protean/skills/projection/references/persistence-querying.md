# Projection Persistence & Querying

## Persisting projections

The examples below use this projection:

```python
class ProductInventory(Projection):
    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)
```

### Creating a projection record

Build a `ProductInventory` and add it through its repository.

### Updating a projection record

Get the record, change a field, and add it again. `add()` handles both create and update.

### Deleting a projection record

Repositories have no `remove()` method. Delete projection records with a query. `delete()` returns the number of records it deleted. `delete()` removes only the records the query returns, and a query returns at most the projection's `limit` (100 by default). To remove every match of a broader filter, such as every product out of stock, lift the limit first.

## Querying projections

### Get by identifier

Add a record, then get it back by its identifier field.

### Query with the repository

`find_by()` filters on one field. `query.all()` returns every record.

## Projection state tracking

Projections track their persistence state via the `state_` attribute. A new, unpersisted projection has `state_.is_new`; after `add()`, it has `state_.is_persisted`.

The actions above run in sequence, against the domain declared above:

```python
domain.init()

with domain.domain_context():
    # Creating a projection record
    inventory = ProductInventory(
        product_id="PROD-001",
        name="Laptop",
        price=999.99,
        stock_quantity=50,
    )
    domain.repository_for(ProductInventory).add(inventory)

    # Updating a projection record
    inventory = domain.repository_for(ProductInventory).get("PROD-001")
    inventory.stock_quantity = 45
    domain.repository_for(ProductInventory).add(inventory)

    # Deleting a projection record
    repo = domain.repository_for(ProductInventory)
    deleted = repo.query.filter(product_id="PROD-001").delete()
    assert deleted == 1

    # Lifting the limit to remove every match of a broader filter
    repo.query.filter(stock_quantity=0).limit(None).delete()

    # Get by identifier
    domain.repository_for(ProductInventory).add(
        ProductInventory(product_id="PROD-001", name="Laptop", price=999.99)
    )
    inventory = domain.repository_for(ProductInventory).get("PROD-001")

    # Query with the repository
    inventory = domain.repository_for(ProductInventory).find_by(name="Laptop")
    all_items = domain.repository_for(ProductInventory).query.all()

    # Projection state tracking
    inventory = ProductInventory(product_id="PROD-002", name="Mouse", price=19.99)
    assert inventory.state_.is_new is True
    domain.repository_for(ProductInventory).add(inventory)
    assert inventory.state_.is_persisted is True
```

## Typical workflow: Projectors populate projections

In an application, a projector fills the projection from domain events:

```python
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on

domain = Domain()


class ProductInventory(Projection):
    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)


class Product(Aggregate):
    name: String(max_length=100, required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)


class ProductAdded(Event, part_of=Product):
    product_id: Identifier(required=True)
    name: String(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer()


class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        repo = current_domain.repository_for(ProductInventory)
        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            price=event.price,
            stock_quantity=event.stock_quantity,
        )
        repo.add(inventory)


domain.init()
```

See `projector` skill for full projector documentation.

## Complete example

See [projection_persistence/domain.py](../assets/projection_persistence/domain.py) for a complete, runnable example.

## Related

- [Basic Projection](basic-projection.md): Defining projections
- [Configuration Options](configuration-options.md): Storage and query configuration
- `projector`: Projectors that populate projections

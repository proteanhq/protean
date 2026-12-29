# Aggregates with Enclosed Entities

Aggregates can contain entities to form object graphs representing complex domain concepts. Entities within aggregates are accessible and modifiable only through the aggregate root.

## Code

The complete implementation is in [assets/aggregate_with_entity/domain.py](../assets/aggregate_with_entity/domain.py).

## Walkthrough

### Defining the Aggregate

```python
class Order(Aggregate):
    customer_id: str
    status: str = field(max_length=20, default="draft")

    line_items: list["LineItem"] = field(default_factory=list)
    shipping_info: "ShippingInfo | None" = None
```

The annotation names the entity the field holds. `list["LineItem"]` holds many line items, and `"ShippingInfo | None"` holds one shipping record or `None`. A quoted annotation can name an entity defined later in the file.

### Defining Entities

```python
from decimal import Decimal


class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price


class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)
    city: str = field(max_length=100)
```

Entities name the aggregate they belong to with the `part_of` parameter.

Protean gives each child a link to its parent. `item.order` returns the order and `item.order_id` returns its id, and the entity declares neither. To point at another aggregate, hold its id: `customer_id: str`.

Creating instances needs an initialized domain and an active domain context.

### Working with Entities

**Adding entities:** `order.line_items.append(item)` adds one entity, and `order.line_items.extend(items)` adds several.

**Removing entities:** `order.line_items.remove(item)` removes one entity, and raises `ValueError` when the list does not hold it.

**Finding entities:** Use `next()` with a default to find one entity, and a list comprehension to find several. Handle the `None` that `next()` returns when no entity matches.

**Accessing entities:** Read `line_items` as a list, and `shipping_info` as the entity or `None`.

**Bidirectional navigation:** From the parent, index into the list. From the child, `order_id` holds just the id, and `order` holds the full aggregate.

The example below runs all of these in order:

```python
domain.init()

with domain.domain_context():
    # Adding entities
    order = Order(customer_id="C123")
    item = LineItem(product_id="P1", quantity=2, unit_price="50.00")
    order.line_items.append(item)

    # Finding entities
    first = LineItem(product_id="P2", quantity=1, unit_price="75.00")
    order.line_items.append(first)

    # One item, or None when nothing matches
    found = next((line for line in order.line_items if line.id == first.id), None)
    assert found is first

    # Every item for one product
    p2_items = [line for line in order.line_items if line.product_id == "P2"]

    # Accessing entities
    for line_item in order.line_items:
        print(line_item.product_id)

    order.shipping_info = ShippingInfo(address="1 Main St", city="Springfield")
    if order.shipping_info:
        print(order.shipping_info.address)

    # Bidirectional navigation
    order.line_items[0].product_id
    order.line_items[0].order_id  # Just the ID
    order.line_items[0].order     # Full aggregate reference

    # Removing entities
    order.line_items.remove(item)

    # Adding multiple entities at once
    more_items = [
        LineItem(product_id="P3", quantity=2, unit_price="50.00"),
        LineItem(product_id="P4", quantity=1, unit_price="75.00"),
    ]
    order.line_items.extend(more_items)

    # A single transaction persists the order, all its line items, and its
    # shipping info together
    domain.repository_for(Order).add(order)
```

## Entity Limits

Protean loads the entire aggregate object graph eagerly. `check` flags an aggregate declaring more entity types than the configured `[lint] aggregate_size_limit` (default 5) as `AGGREGATE_TOO_LARGE`. It counts the entity classes in the cluster, so an aggregate with one child list of a thousand rows is never flagged for size. When an entity has a lifecycle of its own, make it an aggregate.

## Transaction Boundaries

All entities within an aggregate are persisted together in a single transaction. The last step of the example above, `domain.repository_for(Order).add(order)`, persists the order, every line item, and the shipping info in one transaction.

Invariants run when the aggregate or one of its entities changes, not when `add()` persists it. A broken rule raises at the change, before the aggregate reaches the repository.

## Related

- [Aggregates with Value Objects](./with-value-objects.md)
- [Configuration Options](./configuration.md)
- [entity](../../entity/SKILL.md): Detailed entity documentation
- [value-object](../../value-object/SKILL.md): When to use value objects instead

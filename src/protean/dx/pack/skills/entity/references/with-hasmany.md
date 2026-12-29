# A List of Child Entities

A field annotated `list["LineItem"]` holds a collection of child entities in the same aggregate, such as `Order` and its `LineItem`s. It is the most common way to model a collection inside an aggregate. Use a field that holds one entity for a one-to-one link, a list of value objects when the items need no identity, and a separate aggregate when the children have a life of their own. Many-to-many relationships are not supported within an aggregate.

## Code

The complete implementation is in [assets/entity_with_hasmany/domain.py](../assets/entity_with_hasmany/domain.py).

## Walkthrough

### The Aggregate

```python
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()

class Order(Aggregate):
    order_number: str = field(max_length=50)
    customer_id: str
    status: str = field(max_length=20, default="draft")
    line_items: list["LineItem"] = field(default_factory=list)

    @property
    def total_amount(self) -> Decimal:
        """Calculate total from all line items."""
        return sum((item.subtotal for item in self.line_items), Decimal("0"))

    @property
    def total_quantity(self) -> int:
        """Calculate total quantity across all items."""
        return sum(item.quantity for item in self.line_items)

    @property
    def item_count(self) -> int:
        """Get number of line items."""
        return len(self.line_items)

    def add_item(self, product_id: str, product_name: str,
                 quantity: int, unit_price: Decimal):
        """Add a new line item. The LineItem fields validate the values."""
        item = LineItem(
            product_id=product_id,
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price
        )
        self.line_items.append(item)

    def remove_item(self, product_id: str):
        """Remove the items for a product."""
        items = [item for item in self.line_items if item.product_id == product_id]
        if not items:
            raise ValidationError(
                {"line_items": [f"Product {product_id} is not in the order"]}
            )
        for item in items:
            self.line_items.remove(item)

    def clear_items(self):
        """Remove all line items."""
        self.line_items.clear()

    def place(self):
        """Place the order."""
        if not self.line_items:
            raise ValidationError({"line_items": ["Cannot place an empty order"]})
        self.status = "placed"
```

A child list is empty when there are no items and never `None`, so these properties need no `None` checks. Give a money `sum()` a decimal zero as its start value, so an empty order totals a `Decimal` too.

### The Child Entity

```python
class LineItem(Entity, part_of="Order"):
    product_id: str
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)
    discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)
    # Protean adds `order` (the Order object) and `order_id` automatically

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price
```

### Adding Entities to Collection

Read a child list as a Python list. `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` add and remove children. `insert`, `sort`, `reverse`, `*=` and an assignment to an index or a slice raise `NotSupportedError`. `remove` raises `ValueError` when the list does not hold the item. Find one item with `next()`, and find several with a list comprehension.

Creating instances needs an initialized domain and an active domain context:

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    # Create the aggregate
    order = Order(
        order_number="ORD-2024-001",
        customer_id="CUST-12345"
    )

    # Create child entities
    item1 = LineItem(
        product_id="PROD-001",
        product_name="Laptop",
        quantity=1,
        unit_price=Decimal("999.99")
    )
    item2 = LineItem(
        product_id="PROD-002",
        product_name="Mouse",
        quantity=2,
        unit_price=Decimal("29.99")
    )

    # Add entities to the collection
    order.line_items.extend([item1, item2])

    # Get count
    item_count = len(order.line_items)

    # Check if empty
    if not order.line_items:
        print("No items in order")

    # Iterate over entities
    for item in order.line_items:
        print(f"{item.product_name}: ${item.subtotal:.2f}")

    # Access by index
    first_item = order.line_items[0]

    # Get one item by its id, or None when nothing matches
    laptop = next((i for i in order.line_items if i.id == item1.id), None)
    assert laptop is item1

    # Filter items by any condition
    mice = [i for i in order.line_items if i.product_id == "PROD-002"]
    cheap_items = [i for i in order.line_items if i.unit_price < 100]

    # Find and update
    for item in order.line_items:
        if item.product_id == "PROD-001":
            item.quantity = 5  # Update directly

    # Or fetch by id and update
    laptop.quantity = 5

    # Remove a specific entity
    item_to_remove = order.line_items[0]
    order.line_items.remove(item_to_remove)

    # Remove every match
    for mouse in mice:
        order.line_items.remove(mouse)

    # Collection initialization: empty collection (default)
    second_order = Order(order_number="ORD-2024-002", customer_id="C123")
    assert second_order.line_items == []

    # Add items
    second_order.add_item("PROD-001", "Laptop", 1, Decimal("999.99"))
    second_order.add_item("PROD-003", "Monitor", 2, Decimal("249.50"))


def test_child_list():
    with domain.domain_context():
        order = Order(customer_id="C123", order_number="ORD-001")

        # Add items
        item1 = LineItem(product_id="P1", product_name="Item 1",
                         quantity=2, unit_price=Decimal("50.00"))
        item2 = LineItem(product_id="P2", product_name="Item 2",
                         quantity=1, unit_price=Decimal("30.00"))
        order.line_items.extend([item1, item2])

        # Test collection
        assert len(order.line_items) == 2
        assert order.line_items[0].product_id == "P1"
        assert order.total_amount == Decimal("130.00")

        # Test the link to the parent
        assert item1.order == order
        assert item1.order_id == order.id

        # Test removal
        order.line_items.remove(item2)
        assert len(order.line_items) == 1

        # Test a lookup miss
        assert next((i for i in order.line_items if i.id == "missing"), None) is None


test_child_list()
```

## Related

- [One child entity](./with-hasone.md): One-to-one entity relationships
- [Nested entities](./nested-entities.md): Entities containing other entities
- [Aggregates](../../aggregate/SKILL.md): Aggregate patterns with entities

# Nested Entities

An entity can hold other entities, one or a list of them, so an aggregate can be a tree several levels deep, such as Order, then LineItem, then LineItemNote. Every entity in the tree belongs to the same aggregate and is saved in the same transaction. When a branch has a life of its own, make it a separate aggregate.

## Code

The complete implementation is in [assets/entity_nested/domain.py](../assets/entity_nested/domain.py).

## Walkthrough

### The Aggregate Root

```python
from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()

class Order(Aggregate):
    order_number: str = field(max_length=50)
    customer_id: str
    status: str = field(max_length=20, default="draft")

    # First level: aggregate has many line items
    line_items: list["LineItem"] = field(default_factory=list)

    @property
    def total_notes(self) -> int:
        """Count notes across all line items."""
        return sum(len(item.notes) for item in self.line_items)

    def get_items_with_notes(self) -> list:
        """Get all line items that have notes."""
        return [item for item in self.line_items if item.notes]

    def get_all_notes(self) -> list:
        """Get all notes from all line items."""
        all_notes = []
        for item in self.line_items:
            all_notes.extend(item.notes)
        return all_notes

    @invariant.post
    def customization_fees_cannot_exceed_item_price(self):
        for item in self.line_items:
            if item.customization_fee > item.quantity * item.unit_price:
                raise ValidationError(
                    {"_entity": [f"Customization fees exceed the price of {item.product_name}"]}
                )
```

### First-Level Entities

```python
from decimal import Decimal


class LineItem(Entity, part_of="Order"):
    product_id: str
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)

    # Second level: line item has many notes
    notes: list["LineItemNote"] = field(default_factory=list)

    # Second level: line item has many customizations
    customizations: list["LineItemCustomization"] = field(default_factory=list)

    # Protean adds `order` (the Order object) and `order_id` automatically

    @property
    def customization_fee(self) -> Decimal:
        """Calculate total customization fees."""
        return sum((c.price for c in self.customizations), Decimal("0"))

    @property
    def total(self) -> Decimal:
        """Total including customization fees."""
        return self.quantity * self.unit_price + self.customization_fee

    @property
    def has_special_instructions(self) -> bool:
        """Check if item has special notes."""
        return len(self.notes) > 0

    def add_note(self, content: str, author: str = "Customer"):
        """Convenience method to add a note."""
        note = LineItemNote(content=content.strip(), author=author)
        self.notes.append(note)

    def add_customization(self, customization_type: str,
                          details: str, price: Decimal = Decimal("0")):
        """Convenience method to add a customization."""
        custom = LineItemCustomization(
            customization_type=customization_type,
            details=details,
            price=price
        )
        self.customizations.append(custom)
```

Give `sum()` a decimal zero as its start value, so `customization_fee` stays a `Decimal` when there are no customizations.

### Second-Level Entities

```python
from decimal import Decimal


class LineItemNote(Entity, part_of=LineItem):
    content: str
    author: str = field(max_length=100, default="Customer")
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Protean adds `line_item` (the LineItem object) and `line_item_id`


class LineItemCustomization(Entity, part_of=LineItem):
    customization_type: str = field(max_length=50)
    details: str
    price: Decimal = field(precision=19, scale=4, min_value=0, default=Decimal(0))
    # Protean adds `line_item` (the LineItem object) and `line_item_id`
```

Second-level entities:
- Are `part_of` their immediate parent entity (`LineItem`), not the aggregate root
- Name the parent as a class (`part_of=LineItem`) or a string (`part_of="LineItem"`)
- Get a link back to the parent entity automatically, as [Parent Direction](#parent-direction) shows
- Still belong to the `Order` aggregate and are persisted with it

### Building the Hierarchy

Creating instances needs an initialized domain and an active domain context. Build the hierarchy from bottom-up, then add to parent.

- **Navigating the Hierarchy**: navigation works both ways. A child list is empty when there are no items and never `None`, so you can loop over it without a `None` check.
- **Methods for Nested Creation**: a method on the parent entity, such as `LineItem.add_note()` above, keeps nested creation in one place.
- **Validation Across Levels**: a rule that spans the hierarchy belongs in an invariant on the aggregate root, as `customization_fees_cannot_exceed_item_price` on `Order` does. A change to any entity in the hierarchy runs the root's post-invariants, so the rule holds at every level. Field constraints such as `min_value=1` on `quantity` and `min_value=0` on `price` already cover single values, so the invariant checks only the rule that spans levels.
- **Performance Considerations**: loading an aggregate loads every entity in its tree, so fetching `order` below loads `Order` and every `LineItem`, `LineItemNote` and `LineItemCustomization` under it.

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    # Create aggregate
    order = Order(
        order_number="ORD-2024-001",
        customer_id="CUST-12345"
    )

    # Create first-level entity
    item = LineItem(
        product_id="PROD-001",
        product_name="Custom T-Shirt",
        quantity=2,
        unit_price=Decimal("29.99")
    )

    # Create second-level entities (notes)
    note1 = LineItemNote(content="Please use soft fabric", author="Customer")
    note2 = LineItemNote(content="Gift wrap this item", author="Customer")
    item.notes.extend([note1, note2])

    # Create second-level entities (customizations)
    custom1 = LineItemCustomization(
        customization_type="Color",
        details="Navy Blue",
    )
    custom2 = LineItemCustomization(
        customization_type="Engraving",
        details="Happy Birthday!",
        price=Decimal("5.99")
    )
    item.customizations.extend([custom1, custom2])

    # Add first-level entity to aggregate
    order.line_items.append(item)

    # Top-down navigation
    for line_item in order.line_items:
        print(f"Item: {line_item.product_name}")

        # Navigate to second-level entities
        for note in line_item.notes:
            print(f"  Note: {note.content}")

        for custom in line_item.customizations:
            print(f"  Customization: {custom.customization_type}: {custom.details}")

    # Bottom-up navigation
    first_note = order.line_items[0].notes[0]
    # Navigate from note to line item
    parent_item = first_note.line_item
    # Navigate from line item to order
    parent_order = parent_item.order

    # Methods for nested creation
    item.add_note("Deliver after 5pm")
    item.add_customization("Size", "Large")

    # Validation across levels
    mug = LineItem(
        product_id="PROD-002",
        product_name="Mug",
        quantity=1,
        unit_price=Decimal("15.99"),
    )
    gift_order = Order(
        order_number="ORD-2024-002", customer_id="CUST-12345", line_items=[mug]
    )

    try:
        # $50 of engraving on a $15.99 line item
        mug.add_customization("Engraving", "A very long message", Decimal("50"))
    except ValidationError as exc:
        print(exc.messages["_entity"])  # ['Customization fees exceed the price of Mug']

    # Persist, then reload: this loads Order + all LineItems + all Notes + all Customizations
    repository = domain.repository_for(Order)
    repository.add(order)
    order = repository.get(order.id)


def test_nested_entities():
    with domain.domain_context():
        order = Order(order_number="ORD-001", customer_id="C123")

        # Create nested structure
        item = LineItem(product_id="P1", product_name="T-Shirt",
                        quantity=2, unit_price=Decimal("29.99"))

        note = LineItemNote(content="Gift wrap please", author="Customer")
        item.notes.append(note)

        custom = LineItemCustomization(
            customization_type="Color",
            details="Blue",
        )
        item.customizations.append(custom)

        order.line_items.append(item)

        # Test structure
        assert len(order.line_items) == 1
        assert len(order.line_items[0].notes) == 1
        assert len(order.line_items[0].customizations) == 1

        # Test navigation
        assert note.line_item == item
        assert item.order == order


test_nested_entities()
```

## Guidelines for Nested Entities

### Depth Limits

Keep the tree to two or three levels, such as Order, then LineItem, then LineItemNote. [Anti-patterns](anti-patterns.md) shows how to flatten a deeper one.

### Parent Direction

**Make a nested entity `part_of` its immediate parent:**

```python
# fragment
# ✅ Correct: part_of the parent entity; line_item is added automatically
class LineItemNote(Entity, part_of=LineItem):
    content: str

# ❌ Wrong: part_of the root, with a hand-written link to the parent entity
class LineItemNote(Entity, part_of="Order"):
    content: str
    line_item_id: str | None = None
```

Protean adds the link from an entity to its parent for you, from `part_of`.

## Related

- [One child entity](./with-hasone.md): One-to-one entity relationships
- [A list of child entities](./with-hasmany.md): One-to-many entity relationships
- [Aggregates](../../aggregate/SKILL.md): Aggregate design patterns

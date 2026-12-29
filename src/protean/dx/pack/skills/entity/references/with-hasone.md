# One Child Entity

A field annotated with an entity class holds one child entity in the same aggregate. Use it when the related data has its own identity and several fields, such as `Order` and its `ShippingInfo`. Use a list of entities for a one-to-many link, and a value object for simple data with no identity. Many-to-many relationships are not supported within an aggregate.

## Code

The complete implementation is in [assets/entity_with_hasone/domain.py](../assets/entity_with_hasone/domain.py).

## Walkthrough

### The Aggregate

```python
from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()

class Order(Aggregate):
    customer_id: str
    status: str = field(max_length=20, default="pending")
    line_items: list["LineItem"] = field(default_factory=list)
    shipping_info: "ShippingInfo | None" = None  # Optional: None until set

    @property
    def is_shippable(self) -> bool:
        """Check if order can be shipped."""
        return self.shipping_info is not None and len(self.line_items) > 0

    def place(self):
        if self.shipping_info is None:
            raise ValidationError(
                {"shipping_info": ["Shipping info is required to place the order"]}
            )
        self.status = "placed"

    def ship(self):
        if not self.is_shippable:
            raise ValidationError(
                {"_entity": ["Order needs shipping info and at least one item to ship"]}
            )
        self.status = "shipped"


class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
```

### The Child Entity

```python
class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50, default="USA")
    phone: str | None = field(max_length=20, default=None)
    # Protean adds `order` (the Order object) and `order_id` automatically

    @property
    def full_address(self) -> str:
        """Get formatted full address."""
        parts = [self.address, self.city]
        if self.state:
            parts.append(self.state)
        parts.extend([self.postal_code, self.country])
        return ", ".join(parts)
```

### Setting the Child

Creating instances needs an initialized domain and an active domain context:

Set the child by assignment. `shipping_info: "ShippingInfo | None" = None` is `None` until you assign an entity. Check for `None` before using it, as `Order.is_shippable` does above. When only a later step needs the child, check for it in that aggregate method, as `Order.place()` does above. When every order needs the child from the start, annotate the field `shipping_info: "ShippingInfo"` with no default.

```python
domain.init()

with domain.domain_context():
    # Create the aggregate
    order = Order(customer_id="CUST-12345")

    # Create the related entity
    shipping = ShippingInfo(
        address="123 Main Street",
        city="San Francisco",
        state="CA",
        postal_code="94102",
        country="USA",
    )

    # Set the child
    order.shipping_info = shipping

    # Access the related entity
    if order.shipping_info:
        print(f"Shipping to: {order.shipping_info.city}")
        print(f"Address: {order.shipping_info.full_address}")
        # Address: 123 Main Street, San Francisco, CA, 94102, USA

    # None until you assign an entity
    draft = Order(customer_id="CUST-67890")
    assert draft.shipping_info is None
    assert draft.is_shippable is False

    # The aggregate method requires the child
    try:
        draft.place()
    except ValidationError as exc:
        print(exc.messages["shipping_info"])  # ['Shipping info is required to place the order']


def test_one_child():
    with domain.domain_context():
        order = Order(customer_id="C123")
        shipping = ShippingInfo(
            address="123 Main St",
            city="NYC",
            postal_code="10001",
            country="USA"
        )
        order.shipping_info = shipping

        # Test the child is set
        assert order.shipping_info is not None
        assert order.shipping_info.city == "NYC"

        # Test the link to the parent
        assert shipping.order == order
        assert shipping.order_id == order.id


test_one_child()
```

## Related

- [A list of child entities](./with-hasmany.md): One-to-many entity relationships
- [Nested entities](./nested-entities.md): Entities containing other entities
- [Value objects](../../value-object/SKILL.md): When to use value objects instead

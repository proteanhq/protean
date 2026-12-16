# Association Fields

To link to a *different* aggregate, do not use an association field. Store the other
aggregate's id in an `Identifier` field. See [Linking to Another Aggregate](#linking-to-another-aggregate).

## HasOne (One-to-One Relationship)

### Purpose

Use `HasOne` when an aggregate or entity has exactly one related entity.

### Basic Usage

```python
from protean import Aggregate, Entity
from protean.fields import HasOne

domain = Domain(name="HasOne")

class Order(Aggregate):
    customer_id: Identifier(required=True)
    shipping_info = HasOne("ShippingInfo")  # One-to-one

class ShippingInfo(Entity, part_of="Order"):
    address: String(required=True, max_length=500)
    city: String(required=True, max_length=100)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
```

### Access Pattern

```python
domain.init()

with domain.domain_context():
    # Create order with shipping info
    order = Order(customer_id="C123")
    order.shipping_info = ShippingInfo(
        address="123 Main St",
        city="New York",
        state="NY",
        postal_code="10001"
    )

    # Access directly
    print(order.shipping_info.address)  # "123 Main St"

    # Update
    order.shipping_info.city = "Brooklyn"
```

### Optional vs Required

```python
# fragment
# Optional (default)
shipping_info = HasOne("ShippingInfo")  # Can be None

# Required
shipping_info = HasOne("ShippingInfo", required=True)  # Must be set
```

### When to Use HasOne

**Use HasOne when**:
- One parent has exactly one child
- Child has identity (needs to be tracked separately)
- Child is mutable

**Don't use when**:
- Need multiple children (use HasMany)
- Data is immutable (use ValueObject)
- Linking to another aggregate (use an `Identifier` field)

## HasMany (One-to-Many Relationship)

### Purpose

Use `HasMany` when an aggregate or entity has multiple related entities.

### Basic Usage

```python
from decimal import Decimal as D

from protean import Aggregate, Entity

from protean.fields import HasMany

domain = Domain(name="HasMany")

class Order(Aggregate):
    customer_id: Identifier(required=True)
    line_items = HasMany("LineItem")  # One-to-many

class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(required=True, precision=19, scale=4)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price
```

### Auto-Generated Helper Methods

The SKILL.md describes the four methods `HasMany` generates. For
`line_items = HasMany("LineItem")` they are `add_line_items`, `remove_line_items`,
`get_one_from_line_items` and `filter_line_items`. The last two take keyword arguments only.
Do not define these methods yourself.

### Access Patterns

`HasMany` adds, reads, finds and removes items through the auto-generated helpers, all inside one domain context:

```python
from protean.exceptions import ObjectNotFoundError

domain.init()

with domain.domain_context():
    order = Order(customer_id="C123")

    # Add one item
    item1 = LineItem(product_id="P1", quantity=2, unit_price=D("50.00"))
    order.add_line_items([item1])  # Auto-generated helper

    # Add multiple items
    items = [
        LineItem(product_id="P2", quantity=1, unit_price=D("150.00")),
        LineItem(product_id="P3", quantity=3, unit_price=D("25.00"))
    ]
    order.add_line_items(items)  # Auto-generated helper

    # Access collection
    for item in order.line_items:
        print(f"Product: {item.product_id}, Qty: {item.quantity}")

    # Get by index
    first_item = order.line_items[0]

    # Check if empty
    if not order.line_items:
        print("No items in order")

    # Count
    item_count = len(order.line_items)

    # Get by identifier (keyword argument)
    found = order.get_one_from_line_items(id=item1.id)  # Auto-generated
    assert found is item1

    # A miss raises ObjectNotFoundError
    try:
        order.get_one_from_line_items(id="no-such-item")
    except ObjectNotFoundError:
        print("No such line item")

    # Filter by equality
    product_items = order.filter_line_items(product_id="P1")  # Auto-generated

    # For comparisons, filter the collection in Python
    expensive_items = [i for i in order.line_items if i.unit_price > D("100")]

    # Remove specific item
    order.remove_line_items(item1)  # Auto-generated helper

    # Remove by identifier
    other = order.get_one_from_line_items(id=items[0].id)
    assert other is items[0]
    order.remove_line_items(other)
```

### Custom Methods with HasMany

Only create custom methods when you need additional business logic beyond the auto-generated helpers:

```python
from decimal import Decimal as D

domain = Domain(name="HasManyCustomMethods")

class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(required=True, precision=19, scale=4)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price

class Order(Aggregate):
    line_items = HasMany("LineItem")
    # add_line_items(), remove_line_items() are auto-generated!

    def add_product(self, product_id: str, quantity: int, price: D):
        """Custom method with validation and business logic.

        Use this when you need more than adding an item. It still adds
        new items through the generated add_line_items().
        """
        # Custom validation
        if quantity > 100:
            raise ValueError("Quantity exceeds maximum per order")

        # Custom logic
        existing = self.filter_line_items(product_id=product_id)
        if existing:
            # Update existing item
            existing[0].quantity += quantity
        else:
            # Add new item using auto-generated helper
            item = LineItem(product_id=product_id, quantity=quantity, unit_price=price)
            self.add_line_items([item])

    @property
    def total(self) -> D:
        """Calculate order total."""
        return sum((item.subtotal for item in self.line_items), D("0"))

domain.init()
```

### When to Use HasMany

**Use HasMany when**:
- One parent has multiple children
- Children have identity (tracked separately)
- Children are mutable
- Need to add/remove children dynamically

**Don't use when**:
- Simple value collections (use List)
- Immutable data (use ValueObject)
- Linking to other aggregates (use an `Identifier` field)

## ValueObject (Embedded Value Object)

### Purpose

Use `ValueObject` field to embed an immutable value object within an aggregate or entity.

### Basic Usage

```python
from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="ValueObject")

class Money(ValueObject):
    amount: Decimal(required=True, precision=19, scale=4)
    currency: String(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Currency mismatch")
        return Money(amount=self.amount + other.amount, currency=self.currency)

class Order(Aggregate):
    customer_id: Identifier(required=True)
    total = ValueObjectField(Money, required=True)  # Embedded VO
```

### Initialization Patterns

Set a value object field to the value object itself, or set each of its attributes by a flattened name (`{field_name}_{vo_field_name}`). Both produce identical results.

A value object is immutable. Changing one of its fields in place raises `IncorrectUsageError`:

```python
# fragment
# Wrong: cannot modify a value object's field
order.total.amount = D("200.00")
```

Replace the whole value object instead:

```python
from decimal import Decimal as D

domain.init()

with domain.domain_context():
    # Initialize with the object
    order = Order(
        customer_id="C123",
        total=Money(amount=D("100.00"), currency="USD")
    )

    # Initialize by flattened attributes
    other_order = Order(
        customer_id="C456",
        total_amount=D("100.00"),
        total_currency="USD"
    )

    # Access the value object
    print(order.total.amount)    # Decimal('100.00')
    print(order.total.currency)  # "USD"

    # Use its methods
    shipping_cost = Money(amount=D("10.00"), currency="USD")
    grand_total = order.total.add(shipping_cost)

    # Replace the entire value object
    order.total = Money(amount=D("200.00"), currency="USD")
```

### Multiple Value Objects

```python
domain = Domain(name="MultipleValueObjects")

class Money(ValueObject):
    amount: Decimal(required=True, precision=19, scale=4)
    currency: String(max_length=3, default="USD")

class Address(ValueObject):
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)

class Order(Aggregate):
    customer_id: Identifier(required=True)
    shipping_address = ValueObjectField(Address, required=True)
    billing_address = ValueObjectField(Address)  # Optional
    total = ValueObjectField(Money, required=True)

domain.init()
```

### When to Use ValueObject

**Use ValueObject when**:
- Multiple related attributes (amount + currency)
- Immutable data
- Complex validation rules
- Reusable across elements
- Behavior needed (methods like add(), format())

**Don't use when**:
- Single simple value (use simple field)
- Mutable data (use Entity)
- Has identity (use Entity)

See [../assets/add_value_object_field/domain.py](../assets/add_value_object_field/domain.py) for complete example.

## Reference (Link Back to the Parent)

### Purpose

Use `Reference` on an entity to point at its parent: the aggregate root, or the parent entity
when the entity is nested. It is the reverse side of a `HasMany` or `HasOne` field. The
`Reference` named `post` stores the root's id in `post_id` and gives access to the root object
through `post`.

### Basic Usage

```python
from protean import Aggregate, Entity
from protean.fields import Reference

domain = Domain(name="Reference")

class Post(Aggregate):
    title = String(required=True, max_length=200)
    comments = HasMany("Comment")

class Comment(Entity, part_of="Post"):
    body = Text(required=True)
    post = Reference("Post")  # The root this comment belongs to
```

When you leave the `Reference` out, `HasMany` and `HasOne` add it to the entity for you,
named after the aggregate. Declare it yourself when you want a different name.

### Access Pattern

```python
domain.init()

with domain.domain_context():
    post = Post(title="Hello")
    comment = Comment(body="Nice post")
    post.add_comments(comment)

    print(comment.post_id == post.id)  # True
    print(comment.post is post)        # True
```

### When to Use Reference

**Use Reference when**:
- An entity needs to point at the aggregate root it belongs to

**Don't use when**:
- Linking to another aggregate (use an `Identifier` field)
- Linking a root to its children (use HasOne/HasMany)

`protean check` reports a `Reference` to another aggregate as `CROSS_AGGREGATE_REFERENCE`.

## Linking to Another Aggregate

### Purpose

Aggregates link to each other by id only. Add an `Identifier` field that holds the other
aggregate's id. Each aggregate stays its own consistency boundary, and you load the other
one through its repository only when you need it.

### Basic Usage

```python
from datetime import date

domain = Domain(name="IdentifierLink")

class Customer(Aggregate):
    name = String(required=True, max_length=100)
    email = String(required=True, max_length=254)

class Shipment(Aggregate):
    customer_id = Identifier(required=True)  # Holds the Customer's id
    shipped_on = Date(required=True)
```

### Access Pattern

```python
domain.init()

with domain.domain_context():
    customer = Customer(name="Jane Doe", email="jane@example.com")
    domain.repository_for(Customer).add(customer)

    # Store only the id
    shipment = Shipment(customer_id=customer.id, shipped_on=date.today())

    # Load the full aggregate when you need it
    loaded = domain.repository_for(Customer).get(shipment.customer_id)
    print(loaded.name)  # "Jane Doe"
```

An `Identifier` field stores the id as a string, so an `Integer` id of `42` comes back as
`"42"`, and `repository_for(...).get("42")` does not find an aggregate whose id field is
`Integer(identifier=True)`. Give the target aggregate the default id or a `String` id.

### When to Use an Identifier Link

**Use an `Identifier` field when**:
- The other object is an aggregate with its own lifecycle
- You don't need the other aggregate loaded with this one
- Eventual consistency between the two is acceptable

**Don't use when**:
- The other object is inside the same aggregate (use HasOne/HasMany)
- The data is a value with no identity (use a ValueObject field)
- You always need the other aggregate's data (copy the fields you need)

## Common Patterns

### Pattern 1: HasOne with Validation

```python
from protean import Aggregate, Entity
from protean.exceptions import ValidationError

domain = Domain(name="HasOneValidation")

class Order(Aggregate):
    status: String(choices=["draft", "placed", "shipped"])
    shipping_info = HasOne("ShippingInfo")

    @invariant.post
    def placed_orders_must_have_shipping(self):
        if self.status in ["placed", "shipped"] and not self.shipping_info:
            raise ValidationError(
                {"shipping_info": ["Placed orders must have shipping info"]}
            )

class ShippingInfo(Entity, part_of="Order"):
    address: String(required=True, max_length=500)
    city: String(required=True, max_length=100)
```

### Pattern 2: ValueObject in Entity

```python
domain = Domain(name="ValueObjectInEntity")

class Customer(Aggregate):
    name = String(required=True, max_length=100)
    addresses = HasMany("Address")

class Address(Entity, part_of="Customer"):
    street: String(required=True)
    location = ValueObjectField("Coordinates")  # VO in entity

class Coordinates(ValueObject):
    latitude: Float(required=True, min_value=-90.0, max_value=90.0)
    longitude: Float(required=True, min_value=-180.0, max_value=180.0)
```

## See Also

- [Field Types Guide](field-types.md): All available field types
- [Complete association example](../assets/add_association_fields/domain.py)
- [ValueObject example](../assets/add_value_object_field/domain.py)
- [aggregate](../../aggregate/SKILL.md)
- [entity](../../entity/SKILL.md)
- [value-object](../../value-object/SKILL.md)

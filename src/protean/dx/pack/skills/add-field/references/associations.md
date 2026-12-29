# Child Entities, Value Objects and Links

The annotation of a field names what the field holds: one child entity, a list of child
entities, or a value object. A field that links to a *different* aggregate holds that
aggregate's id. See [Linking to Another Aggregate](#linking-to-another-aggregate).

## One Child Entity

### Purpose

Annotate a field with an entity class when an aggregate or entity has one related entity.

### Basic Usage

```python
from protean import Aggregate, Entity
from protean.fields import field

domain = Domain(name="OneChild")

class Order(Aggregate):
    customer_id: str
    shipping_info: "ShippingInfo | None" = None  # One-to-one

class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)
    city: str = field(max_length=100)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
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
# Optional
shipping_info: "ShippingInfo | None" = None  # Can be None

# Required
shipping_info: "ShippingInfo"  # Must be set
```

### When to Use One Child Entity

**Use it when**:
- One parent has exactly one child
- Child has identity (needs to be tracked separately)
- Child is mutable

**Don't use when**:
- The parent has several children (use a child list)
- The data is immutable (use a value object)
- The other object is an aggregate (hold its id)

## A List of Child Entities

### Purpose

Annotate a field with a list of an entity class when an aggregate or entity has several
related entities.

### Basic Usage

```python
from decimal import Decimal

from protean import Aggregate, Entity
from protean.fields import field

domain = Domain(name="ChildList")

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)  # One-to-many

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price
```

### Access Patterns

Add, read, find and remove items with the list's own operations, all inside one domain context:

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    order = Order(customer_id="C123")

    # Add one item
    item1 = LineItem(product_id="P1", quantity=2, unit_price=Decimal("50.00"))
    order.line_items.append(item1)

    # Add multiple items
    items = [
        LineItem(product_id="P2", quantity=1, unit_price=Decimal("150.00")),
        LineItem(product_id="P3", quantity=3, unit_price=Decimal("25.00"))
    ]
    order.line_items.extend(items)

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

    # Find one item by its id
    found = next((i for i in order.line_items if i.id == item1.id), None)
    assert found is item1

    # `next()` returns its default when no item matches
    missing = next((i for i in order.line_items if i.id == "no-such-item"), None)
    if missing is None:
        print("No such line item")

    # Find every item that matches
    product_items = [i for i in order.line_items if i.product_id == "P1"]
    expensive_items = [i for i in order.line_items if i.unit_price > Decimal("100")]

    # Remove specific item
    order.line_items.remove(item1)

    # Removing an item the list does not hold raises ValueError
    try:
        order.line_items.remove(item1)
    except ValueError:
        print("The order does not hold this item")
```

### Methods That Change a Child List

Write an aggregate method when a change to the list needs business logic:

```python
from decimal import Decimal

domain = Domain(name="ChildListMethods")

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price

class Order(Aggregate):
    line_items: list["LineItem"] = field(default_factory=list)

    def add_product(self, product_id: str, quantity: int, price: Decimal):
        """Add a product, or raise the quantity of a product the order holds."""
        if quantity > 100:
            raise ValueError("Quantity exceeds maximum per order")

        existing = [item for item in self.line_items if item.product_id == product_id]
        if existing:
            existing[0].quantity += quantity
        else:
            item = LineItem(product_id=product_id, quantity=quantity, unit_price=price)
            self.line_items.append(item)

    @property
    def total(self) -> Decimal:
        """Calculate order total."""
        return sum((item.subtotal for item in self.line_items), Decimal("0"))

domain.init()
```

### When to Use a Child List

**Use it when**:
- One parent has multiple children
- Children have identity (tracked separately)
- Children are mutable
- Need to add/remove children dynamically

**Don't use when**:
- The items are simple values (use `list[str]` or `list[int]`)
- The items are immutable (use a list of value objects)
- The items are aggregates (hold their ids)

## A Value Object

### Purpose

Annotate a field with a value object class to embed the value object in an aggregate or entity.

### Basic Usage

```python
from decimal import Decimal

from protean import Aggregate, ValueObject
from protean.fields import field

domain = Domain(name="EmbeddedValueObject")

class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Currency mismatch")
        return Money(amount=self.amount + other.amount, currency=self.currency)

class Order(Aggregate):
    customer_id: str
    total: Money  # Embedded VO
```

### Initialization Patterns

Set a value object field to the value object itself. A flattened keyword (`{field_name}_{vo_field_name}`) raises `ValidationError`.

A value object is immutable. Changing one of its fields in place raises `IncorrectUsageError`:

```python
# fragment
from decimal import Decimal

# Wrong: cannot modify a value object's field
order.total.amount = Decimal("200.00")
```

Replace the whole value object instead:

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    # Initialize with the object
    order = Order(
        customer_id="C123",
        total=Money(amount=Decimal("100.00"), currency="USD")
    )

    # Access the value object
    print(order.total.amount)    # Decimal('100.00')
    print(order.total.currency)  # "USD"

    # Use its methods
    shipping_cost = Money(amount=Decimal("10.00"), currency="USD")
    grand_total = order.total.add(shipping_cost)

    # Replace the entire value object
    order.total = Money(amount=Decimal("200.00"), currency="USD")
```

### Multiple Value Objects

```python
from decimal import Decimal

domain = Domain(name="MultipleValueObjects")

class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)
    postal_code: str = field(max_length=20)

class Order(Aggregate):
    customer_id: str
    shipping_address: Address
    billing_address: Address | None = None  # Optional
    total: Money

domain.init()
```

### When to Use a Value Object

**Use it when**:
- Multiple related attributes (amount + currency)
- Immutable data
- Complex validation rules
- Reusable across elements
- Behavior needed (methods like add(), format())

**Don't use when**:
- Single simple value (use a simple field)
- Mutable data (use an entity)
- Data with identity (use an entity)

See [../assets/add_value_object_field/domain.py](../assets/add_value_object_field/domain.py) for complete example.

## The Link Back to the Parent

### Purpose

Protean links each child entity to its parent: the aggregate root, or the parent entity when
the entity is nested. The child of a `Post` gets two attributes. `post_id` holds the parent's
id, and `post` holds the parent object. The child class declares neither.

### Basic Usage

```python
from protean import Aggregate, Entity
from protean.fields import field

domain = Domain(name="ParentLink")

class Post(Aggregate):
    title: str = field(max_length=200)
    comments: list["Comment"] = field(default_factory=list)

class Comment(Entity, part_of="Post"):
    body: str
```

To store the parent's id under another name, pass `via` on the parent's field:
`comments: list["Comment"] = field(default_factory=list, via="article_id")`.

### Access Pattern

```python
domain.init()

with domain.domain_context():
    post = Post(title="Hello")
    comment = Comment(body="Nice post")
    post.comments.append(comment)

    print(comment.post_id == post.id)  # True
    print(comment.post is post)        # True
```

`protean check` reports a `Reference` to another aggregate as `CROSS_AGGREGATE_REFERENCE`.

## Linking to Another Aggregate

### Purpose

Aggregates link to each other by id only. Add a field that holds the other aggregate's id. Each aggregate stays its own consistency boundary, and you load the other
one through its repository only when you need it.

### Basic Usage

```python
from datetime import date

domain = Domain(name="AggregateLink")

class Customer(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=254)

class Shipment(Aggregate):
    customer_id: str  # Holds the Customer's id
    shipped_on: date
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

Annotate the link with the type of the other aggregate's id. A `str` field refuses an `int`
id. To state the type once, name it with `type CustomerId = str`, and use `CustomerId` on the
`Customer` id and on every field that links to a customer.

A field annotated with the other aggregate's class, such as `customer: Customer`, raises
`IncorrectUsageError`:

> Field `customer` of `Shipment` names the aggregate `Customer`. A field holds another aggregate only by its identifier. Declare a field that holds the identifier of `Customer` in its place.

### When to Link by Id

**Hold the id when**:
- The other object is an aggregate with its own lifecycle
- You don't need the other aggregate loaded with this one
- Eventual consistency between the two is acceptable

**Don't use when**:
- The other object is inside the same aggregate (name the entity in the annotation)
- The data is a value with no identity (name the value object in the annotation)
- You always need the other aggregate's data (copy the fields you need)

## Common Patterns

### Pattern 1: One Child Entity with Validation

```python
from protean import Aggregate, Entity
from protean.exceptions import ValidationError

domain = Domain(name="OneChildValidation")

class Order(Aggregate):
    status: str | None = field(
        max_length=20, choices=["draft", "placed", "shipped"], default=None
    )
    shipping_info: "ShippingInfo | None" = None

    @invariant.post
    def placed_orders_must_have_shipping(self):
        if self.status in ["placed", "shipped"] and not self.shipping_info:
            raise ValidationError(
                {"shipping_info": ["Placed orders must have shipping info"]}
            )

class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)
    city: str = field(max_length=100)
```

### Pattern 2: Value Object in an Entity

```python
domain = Domain(name="ValueObjectInEntity")

class Customer(Aggregate):
    name: str = field(max_length=100)
    addresses: list["Address"] = field(default_factory=list)

class Address(Entity, part_of="Customer"):
    street: str = field(max_length=200)
    location: "Coordinates | None" = None  # VO in entity

class Coordinates(ValueObject):
    latitude: float = field(min_value=-90.0, max_value=90.0)
    longitude: float = field(min_value=-180.0, max_value=180.0)
```

## See Also

- [Field Types Guide](field-types.md): All available field types
- [Complete child entity example](../assets/add_association_fields/domain.py)
- [Value object example](../assets/add_value_object_field/domain.py)
- [aggregate](../../aggregate/SKILL.md)
- [entity](../../entity/SKILL.md)
- [value-object](../../value-object/SKILL.md)

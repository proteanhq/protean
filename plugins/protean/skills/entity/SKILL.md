---
name: entity
description: Define a Protean entity, a domain object with unique identity that is part of an aggregate. Entities are similar to aggregates but don't manage their own persistence; they're always accessed through their parent aggregate. Use when adding objects with identity to an existing aggregate, when modeling concepts that have identity but are not standalone (like LineItem in Order, Comment in Post), when the user asks to "add an entity", "create a child object", or when they describe a concept that has identity but must be part of a larger aggregate. Entities cannot exist independently and are always persisted through their aggregate.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
---

# Entity

An entity is an object with its own identity that lives inside an aggregate and is loaded and saved with it. This skill defines entities: their fields, child entities, options and invariants.

## Basic structure

An entity is a class that subclasses `Entity`. It names the aggregate it belongs to as a class keyword:

```python
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)
```

`customer_id` and `product_id` hold the ids of other aggregates. An annotation that names another aggregate, such as `customer: Customer`, raises `IncorrectUsageError`.

## Key rules

1. **Entities must be part of an aggregate**: Use `part_of` parameter to associate with parent aggregate. **Use a string reference** (`part_of="Order"`), as [Entity with part_of](#entity-with-part_of) explains. A nested entity names its parent entity (`part_of=LineItem` or `part_of="LineItem"`)
2. **Entities have automatic identity**: Protean adds an `id` field and generates its value, unless the class declares its own identifier or sets `auto_add_id_field=False`
3. **Entities get an automatic link to their parent**: `item.order` holds the parent and `item.order_id` its id. The entity declares neither
4. **Entities are accessed through aggregates**: Never query or update entities directly
5. **Entities are persisted with aggregates**: They use the same persistence store as their parent
6. **Entities can contain other entities**: Annotate a field with one entity class, or with a list of it
7. **Entities cannot be root elements**: They must always be part of an aggregate
8. **Entities are mutable**: Their state can change while maintaining identity

## Defining entities

### Simple entity

```python
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()

class Post(Aggregate):
    title: str = field(max_length=200)
    comments: list["Comment"] = field(default_factory=list)

class Comment(Entity, part_of="Post"):
    content: str = field(max_length=500)
    author: str = field(max_length=100)
    # Automatically gets: id field
    # Automatically gets: post, the Post object
    # Automatically gets: post_id, the post's id
```

### Entity with part_of

**Use a string reference to the aggregate** for `part_of` to avoid circular dependencies. A nested entity names its parent entity instead (see [Nested entities](references/nested-entities.md)):

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int
```

**Why string references?** Aggregates, entities, and value objects are often defined in the same file. The aggregate names the entity in an annotation, `list["LineItem"]`, and the entity names the aggregate in `part_of`. If the entity uses a class reference (`part_of=Order`), it must be defined *after* the aggregate, but the aggregate's annotation needs the entity to exist too. Using string references on both sides (`list["LineItem"]` and `part_of="Order"`) breaks this circular dependency and allows elements to be defined in any order.

## Child entities

### One child entity

A field annotated with an entity class holds one child:

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str
    shipping_info: "ShippingInfo | None" = None

class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)
    city: str = field(max_length=100)
```

Read and assign the child through the field: `order.shipping_info = ShippingInfo(...)`. Without `| None = None`, the order needs a child when it is created.

### A list of child entities

A field annotated with a list of an entity class holds many children:

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str
    shipping_info: "ShippingInfo | None" = None
    line_items: list["LineItem"] = field(default_factory=list)

class ShippingInfo(Entity, part_of="Order"):
    address: str = field(max_length=500)

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
```

Change and search the list with Python's list operations:

- `order.line_items.append(item)`: Add one item
- `order.line_items.extend(items)`: Add several items
- `order.line_items.remove(item)`: Remove an item. It raises `ValueError` when the list does not hold the item
- `next((item for item in order.line_items if item.id == item_id), None)`: Find one item, or `None`
- `[item for item in order.line_items if item.product_id == "P1"]`: Find every item that matches

Protean runs the aggregate's invariants on every change to the list, and undoes a change that breaks one. Write an aggregate method, such as `add_item()`, when a change needs business logic.

### The link to the parent

Every entity gets a link to its parent. A `LineItem` that is part of `Order` gets `item.order`, which returns the `Order` object, and `item.order_id`, which holds the order's id. [Adding, accessing, updating and removing entities](#adding-accessing-updating-and-removing-entities) shows both in use.

## Configuration options

### Sharing fields through a base class

To share fields between entities, declare a base class with `abstract=True`. Each concrete subclass is an entity. When the base holds a list of child entities, the child's `part_of` names a concrete entity or the aggregate. `domain.init()` raises `ConfigurationError` when it names the abstract base:

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str

class BaseLineItem(Entity, abstract=True):
    quantity: int

class ProductLineItem(BaseLineItem, part_of="Order"):
    product_id: str
    # Inherits quantity from BaseLineItem
```

The abstract base is not registered with the domain, so it gets no table, no link to a parent and no `id` field. A base without `abstract=True` is a concrete entity, so it needs its own `part_of`.

### `auto_add_id_field`

Control automatic ID field generation:

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order", auto_add_id_field=False):
    # You must provide your own identifier field
    line_number: int = field(identifier=True)
    product_id: str
```

## Working with entities

Creating instances needs an initialized domain and an active domain context, so the examples call `domain.init()` once and wrap their code in `with domain.domain_context():`. They use this model:

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
```

### Adding, accessing, updating and removing entities

```python
domain.init()

with domain.domain_context():
    order = Order(customer_id="C123")

    # Create and add an entity
    item = LineItem(product_id="P1", quantity=2)
    order.line_items.append(item)

    # Or add multiple
    items = [
        LineItem(product_id="P2", quantity=1),
        LineItem(product_id="P3", quantity=4),
    ]
    order.line_items.extend(items)

    domain.repository_for(Order).add(order)
    order_id = order.id

    # Access via aggregate
    order = domain.repository_for(Order).get(order_id)
    line_items = order.line_items  # List of LineItem entities

    # Iterate over entities
    for line_item in order.line_items:
        print(f"Product: {line_item.product_id}, Qty: {line_item.quantity}")

    # Access the parent from an entity
    parent_order = item.order  # Returns the Order object
    parent_id = item.order_id  # Returns the order's ID

    # Update through aggregate
    order = domain.repository_for(Order).get(order_id)
    order.line_items[0].quantity = 5  # Update entity
    domain.repository_for(Order).add(order)  # Save aggregate

    # Remove through aggregate
    order = domain.repository_for(Order).get(order_id)
    item_to_remove = order.line_items[0]
    order.line_items.remove(item_to_remove)
    domain.repository_for(Order).add(order)  # Save aggregate
```

## Entity behavior

### Methods and properties

Entities can have methods and computed properties:

```python
from decimal import Decimal

domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        """Calculate line item subtotal."""
        return self.quantity * self.unit_price

    def increase_quantity(self, amount: int):
        """Increase quantity by specified amount."""
        if amount <= 0:
            raise ValueError("Amount must be positive")
        self.quantity += amount
```

### Validation and invariants

Entities support three levels of validation (use in this order):

**1. Field-level constraints**: For data type validations and simple constraints.

**Important**: Always define data type validations at the field level using built-in parameters. Never validate these manually in methods.

```python
from decimal import Decimal

domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=50, min_length=3)
    quantity: int = field(min_value=1, max_value=1000)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)
```

**Common field validation parameters**:
- **Every field**: `validators`
- **Every field that holds no child entity and is not the identifier**: `default`. A default value that is a list, a set or a dict needs `default_factory`
- **Every field that holds no child entity**: `default_factory`
- **Every field that holds no child entity and no dict**: `unique`
- **One optional child entity**: `default=None`
- **A list of child entities**: `default_factory=list`, which makes the list optional
- **A field that holds one simple value, such as a `str`, an `int` or an Enum member**: `choices`. A `list`, `set` or `dict` field does not take it
- **`str`**: `max_length`, `min_length`, `sanitize`
- **`int`, `float`, `Decimal`**: `min_value`, `max_value`
- **`Decimal`**: `precision`, `scale` (use `field(precision=19, scale=4)` for money)

A field with no default is required.

**2. Business rules as invariants**: For cross-field validations and domain logic, one business rule per invariant.

```python
from decimal import Decimal

from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)

    @invariant.post
    def large_discount_needs_bulk_quantity(self):
        """Granular business rule: discounts above 20% need 10 or more units.

        An aggregate runs the post invariants of each entity it holds, when the
        entity joins and after every later change in the aggregate.
        """
        if self.discount_percent > 20 and self.quantity < 10:
            raise ValidationError(
                {"_entity": ["Discounts above 20% need a quantity of 10 or more"]}
            )

    @invariant.post
    def quantity_times_price_must_be_reasonable(self):
        """Granular business rule: total price sanity check.

        Keep each invariant focused on ONE business constraint.
        """
        total = self.quantity * self.unit_price
        if total > 1_000_000:  # Business limit
            raise ValidationError(
                {"_entity": ["Line item total exceeds maximum allowed"]}
            )

    @property
    def subtotal(self) -> Decimal:
        """Calculate line item subtotal."""
        base = self.quantity * self.unit_price
        discount = base * Decimal(str(self.discount_percent)) / 100
        return base - discount
```

**Note**: Entity invariants are validated as part of the aggregate's validation. An aggregate runs the post-invariants of each entity it holds, when the entity joins and after every later change in the aggregate. An entity built on its own runs its field checks and status transitions only. A change to an entity in an aggregate also runs the aggregate root's post-invariants. `repository.add()` does not check them again, so an invalid change fails at the assignment, not at save time.

## Common mistakes

❌ **Querying entities directly**
```python
# fragment
# Don't do this
comments = domain.repository_for(Comment).filter(author="John")
```

✅ **Access through aggregate**: Load the aggregate and search its list, `[c for c in post.comments if c.author == "John"]`.

---

❌ **Entity containing another entity as a class attribute**
```python
# fragment
class LineItem(Entity, part_of="Order"):
    note = Comment()  # Wrong: annotate the field with the entity class
```

✅ **Name the entity in the annotation**:
```python
domain = Domain()

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    notes: list["LineItemNote"] = field(default_factory=list)

class LineItemNote(Entity, part_of=LineItem):
    content: str | None = field(max_length=500, default=None)
```

A nested entity is `part_of` its parent entity, not the aggregate. Pass the parent entity as a class or as a string.

---

❌ **Using entity as aggregate root**
```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)

# Don't persist entities directly
domain.repository_for(LineItem).add(item)  # Wrong!
```

✅ **Persist through aggregate**: Add the entity to its aggregate, as in [Adding, accessing, updating and removing entities](#adding-accessing-updating-and-removing-entities), and persist the aggregate.

## Examples

- [Simple entity](assets/entity_simple/domain.py): a minimal entity inside an aggregate

## Detailed references

- [One child entity](references/with-hasone.md): One-to-one entity relationships
- [A list of child entities](references/with-hasmany.md): One-to-many entity relationships
- [Nested entities](references/nested-entities.md): Entities containing other entities
- [Configuration options](references/configuration.md): Entity configuration and customization
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

## Related skills

- [aggregate](../aggregate/SKILL.md): Learn about aggregates that contain entities
- [value-object](../value-object/SKILL.md): When to use value objects instead of entities

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports

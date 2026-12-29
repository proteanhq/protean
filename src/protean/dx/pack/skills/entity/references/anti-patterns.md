# Entity Anti-Patterns

## 1. Entity Without `part_of`

❌ **Wrong: Defining entity without aggregate association**

```python
# fragment
class Comment(Entity):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=100, default=None)
```

**Error:** `IncorrectUsageError` with the message `` Entity `Comment` needs to be associated with an Aggregate ``

✅ **Correct: Always specify the parent aggregate**

```python
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()

class Post(Aggregate):
    title: str = field(max_length=200)
    comments: list["Comment"] = field(default_factory=list)

class Comment(Entity, part_of="Post"):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=100, default=None)
```

---

## 2. Querying Entities Directly

❌ **Wrong: Accessing entities through their own repository**

```python
# fragment
# Don't do this
comment_repo = domain.repository_for(Comment)
comments = comment_repo.filter(author="John")
```

✅ **Correct: Access entities through their aggregate**

The example below reuses the `Post` and `Comment` classes from pattern 1. It also shows pattern 3's correct persistence through the aggregate.

```python
domain.init()

with domain.domain_context():
    post = Post(title="Hello", comments=[Comment(content="Nice", author="John")])
    domain.repository_for(Post).add(post)
    post_id = post.id

    # Get the aggregate first
    post = domain.repository_for(Post).get(post_id)

    # Access entities through the aggregate
    comments = [item for item in post.comments if item.author == "John"]

    # Persist new entities through the aggregate, not directly
    comment = Comment(content="Great post!", author="John")
    post.comments.append(comment)
    domain.repository_for(Post).add(post)
```

---

## 3. Persisting Entities Directly

❌ **Wrong: Saving entities without their aggregate**

```python
# fragment
comment = Comment(content="Great post!", author="John")
domain.repository_for(Comment).add(comment)  # Wrong!
```

Protean does not stop this: `domain.repository_for(Comment)` returns a repository, and `add()` saves the comment with no post. The comment is then an orphan outside its aggregate, and the post's invariants never ran.

✅ **Correct: Persist through the aggregate**

Pattern 2's example above shows this: it fetches `post` through the repository, then calls `post.comments.append(comment)` before saving the aggregate, never `domain.repository_for(Comment)`.

---

## 4. Using Entity When Value Object is Better

❌ **Wrong: Creating entity for data without identity**

```python
# fragment
class Money(Entity, part_of="Order"):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)
```

✅ **Correct: Use value object for data without identity**

```python
from decimal import Decimal

from protean.fields import field

domain = Domain()

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)

class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    unit_price: Money
```

**Why:** Value objects are immutable and compared by value, which is appropriate for money.

**When to use Entity vs Value Object:**
- Entity: Has identity, mutable, lifecycle matters (LineItem, Comment, Address that can be updated)
- Value Object: No identity, immutable, only value matters (Money, DateRange, Coordinates)

---

## 5. Circular References Between Entities

❌ **Wrong: Creating circular dependencies**

```python
# fragment
class LineItem(Entity, part_of="Order"):
    related_item: "RelatedLineItem | None" = None

class RelatedLineItem(Entity, part_of="Order"):
    parent_item: LineItem | None = None
```

✅ **Correct: Give one entity the other as its child**

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    related_items: list["RelatedLineItem"] = field(default_factory=list)

class RelatedLineItem(Entity, part_of=LineItem):
    product_id: str
    relationship_type: str = field(max_length=50)  # "bundle", "addon", etc.
    # Automatically gets line_item, the LineItem that holds it
```

`RelatedLineItem` is `part_of` its parent entity, passed as a class. Protean adds `line_item` and `line_item_id` on its own.

---

## 6. Deep Entity Nesting (Too Many Levels)

❌ **Wrong: Creating deep hierarchies**

```python
# fragment
Order → LineItem → Note → Reply → SubReply → Attachment  # 6 levels!
```

✅ **Correct: Keep hierarchies shallow (2-3 levels max)**

```python
# fragment
# Better: Limit depth
Order → LineItem → Note  # 3 levels

# Or: Flatten structure
Order → LineItem
Order → Note (holding the LineItem's id in a `str` field)
```

---

## 7. Missing Validation in Entities

❌ **Wrong: No validation on entity fields or methods**

```python
# fragment
class LineItem(Entity, part_of="Order"):
    quantity: int | None = None  # No constraints!
    # Can be negative!
    unit_price: Decimal | None = field(precision=19, scale=4, default=None)

    def set_quantity(self, qty):
        self.quantity = qty  # No validation!
```

✅ **Correct: Put constraints on the fields**

```python
from decimal import Decimal

domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    quantity: int = field(min_value=1, max_value=9999)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))

    def set_quantity(self, qty: int):
        # The field constraints reject 0 or 10000 with a ValidationError
        self.quantity = qty
```

**Why:** Field constraints run on every assignment, so the entity cannot hold an invalid value. Rules that span several fields belong in invariants.

---

## 8. Entity Referencing Another Aggregate

❌ **Wrong: Entity directly referencing another aggregate**

```python
# fragment
class Customer(Aggregate):
    name: str = field(max_length=100)

class LineItem(Entity, part_of="Order"):
    customer: Customer | None = None  # Wrong! Raises IncorrectUsageError
```

The annotation raises `IncorrectUsageError` when Python runs the class statement. For an old `Reference` field that names another aggregate, `protean check` reports `CROSS_AGGREGATE_REFERENCE`. A `Reference` field is only for an entity pointing at its parent: the aggregate root, or the parent entity when the entity is nested.

✅ **Correct: Use IDs to reference other aggregates**

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str  # Just the ID
    line_items: list["LineItem"] = field(default_factory=list)

class LineItem(Entity, part_of="Order"):
    product_id: str  # Just the ID, not the Product aggregate
    quantity: int
```

---

## 9. Anemic Entities (No Behavior)

❌ **Wrong: Entity with only data, no behavior**

```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    unit_price: Decimal = field(precision=19, scale=4)
    # No methods, no computed properties, just data
```

✅ **Correct: Add behavior to entities**

```python
from decimal import Decimal

domain = Domain()

class Order(Aggregate):
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)
    discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)

    @property
    def subtotal(self) -> Decimal:
        """Calculate line item subtotal."""
        return self.quantity * self.unit_price

    @property
    def discount_amount(self) -> Decimal:
        """Calculate discount amount, rounded to the money fields' scale."""
        return (self.subtotal * Decimal(str(self.discount_percent)) / 100).quantize(Decimal("0.0001"))

    @property
    def total(self) -> Decimal:
        """Calculate total after discount."""
        return self.subtotal - self.discount_amount

    def apply_discount(self, percent: float):
        """Apply a discount. The field rejects values outside 0-100."""
        self.discount_percent = percent

    def increase_quantity(self, amount: int):
        """Increase quantity with validation."""
        if amount <= 0:
            raise ValueError("Amount must be positive")
        self.quantity += amount
```

---

## 10. Assuming an Optional Child Is Always Set

❌ **Wrong: Reading through an optional child without checking for None**

```python
# fragment
class Order(Aggregate):
    line_items: list["LineItem"] = field(default_factory=list)
    shipping_info: "ShippingInfo | None" = None

    @property
    def shipping_city(self) -> str:
        # Raises AttributeError when no ShippingInfo has been set
        return self.shipping_info.city
```

A field declared `| None = None` is `None` until an entity is assigned, so the error shows up only for orders without one.

✅ **Correct: Check the optional child for None, and iterate the list directly**

```python
from decimal import Decimal

domain = Domain()

class Order(Aggregate):
    customer_id: str
    line_items: list["LineItem"] = field(default_factory=list)
    shipping_info: "ShippingInfo | None" = None

    @property
    def total(self) -> Decimal:
        # A child list is empty when there are no items, never None
        return sum((item.total for item in self.line_items), Decimal("0"))

    @property
    def shipping_city(self) -> str | None:
        if self.shipping_info is None:
            return None
        return self.shipping_info.city

class LineItem(Entity, part_of="Order"):
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))

class ShippingInfo(Entity, part_of="Order"):
    city: str = field(max_length=100)
```

---

## 11. Using Entities in Different Aggregates

❌ **Wrong: Reusing entity class across aggregates**

```python
# fragment
class Address(Entity, part_of="Order"):
    street: str = field(max_length=200)
    city: str = field(max_length=100)

class Customer(Aggregate):
    # Can't use the same Address entity!
    # It's already part of Order
    billing_address: Address | None = None  # Error!
```

An entity class belongs to one aggregate only.

✅ **Correct: Use value objects for shared concepts**

```python
domain = Domain()

class Address(ValueObject):
    """Reusable address value object."""
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    postal_code: str = field(max_length=20)

class Order(Aggregate):
    shipping_address: Address

class Customer(Aggregate):
    billing_address: Address
```

---

## Related

- [Entity basics](../SKILL.md): Core entity concepts
- [Aggregate patterns](../../aggregate/references/anti-patterns.md): Aggregate anti-patterns
- [Value objects](../../value-object/SKILL.md): When to use value objects

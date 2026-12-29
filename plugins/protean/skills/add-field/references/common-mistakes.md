# Common Mistakes When Adding Fields

## Field Type Selection Mistakes

### Mistake 1: Using `str` for Numeric Values

**Problem**: Storing numbers as strings loses type safety and makes calculations difficult.

**Bad**:
```python
# fragment
class Product(Aggregate):
    price: str | None = field(max_length=100, default=None)  # Wrong type!
    quantity: str | None = field(max_length=100, default=None)  # Wrong type!
    discount: str | None = field(max_length=100, default=None)  # Wrong type!
```

**Good**:
```python
from decimal import Decimal


class Product(Aggregate):
    price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    quantity: int = field(min_value=0)
    discount: float = field(min_value=0.0, max_value=100.0, default=0.0)
```

### Mistake 2: Leaving a Short String Unbounded

**Problem**: A `str` field with no `max_length` accepts text of any length.

**Bad**:
```python
# fragment
class User(Aggregate):
    username: str  # No length limit!
    status: str  # No length limit!
```

**Good**:
```python
class User(Aggregate):
    username: str = field(max_length=50, min_length=3)
    status: str | None = field(
        max_length=20, choices=["active", "inactive", "banned"], default=None
    )
```

### Mistake 3: Using Simple Fields Instead of Value Objects

**Problem**: Related attributes scattered across fields instead of cohesive value object.

**Bad**:
```python
# fragment
class Order(Aggregate):
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    # Related but separate
    total_currency: str | None = field(max_length=3, default=None)

    shipping_street: str | None = field(max_length=100, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_state: str | None = field(max_length=100, default=None)
    # Many related fields
    shipping_postal_code: str | None = field(max_length=50, default=None)
```

**Good**:
```python
from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)

class Order(Aggregate):
    total: Money | None = None  # Cohesive
    shipping_address: Address | None = None  # Cohesive
```

### Mistake 4: Wrong Field for Collections

**Problem**: Using a list of entities for simple values, or a list of any value for entities.

**Bad**:
```python
# fragment
from typing import Any


# Using entities for simple strings
class Tag(Entity, part_of="Product"):
    name: str = field(max_length=100)

class Product(Aggregate):
    tags: list["Tag"] = field(default_factory=list)  # Overkill for strings!

# Using a list of any value for entities
class Order(Aggregate):
    line_items: list[Any] = field(default_factory=list)  # Wrong! Name the entity
```

**Good**:
```python
class Product(Aggregate):
    tags: list[str] = field(default_factory=list)  # Simple list for strings

class Order(Aggregate):
    line_items: list["LineItem"] = field(default_factory=list)  # Names the entity
```

## Validation Strategy Mistakes

### Mistake 5: Not Using Field-Level Validation

**Problem**: Manual validation in methods instead of built-in field parameters.

**Bad**:
```python
# fragment
class Product(Aggregate):
    price: Decimal = field(precision=19, scale=4)  # No limits!
    stock_count: int = 0  # No limits!

    def set_price(self, new_price: Decimal):
        # Manual validation repeated everywhere
        if new_price <= 0:
            raise ValueError("Price must be positive")
        if new_price > 999999.99:
            raise ValueError("Price too high")
        self.price = new_price

    def adjust_stock(self, delta: int):
        # Manual validation repeated
        new_stock = self.stock_count + delta
        if new_stock < 0:
            raise ValueError("Stock cannot be negative")
        self.stock_count = new_stock
```

**Good**:
```python
from decimal import Decimal


class Product(Aggregate):
    # Field-level validation automatically enforced
    price: Decimal = field(
        precision=19, scale=4, min_value=Decimal("0.01"), max_value=Decimal("999999.99")
    )
    stock_count: int = field(min_value=0, default=0)

    def set_price(self, new_price: Decimal):
        self.price = new_price  # Field validates automatically

    def adjust_stock(self, delta: int):
        self.stock_count += delta  # Field validates automatically
```

### Mistake 6: Using Invariants for Single-Field Constraints

**Problem**: Invariants for simple field validations instead of field parameters.

**Bad**:
```python
# fragment
from protean import Aggregate
from protean.exceptions import ValidationError


class Product(Aggregate):
    price: Decimal = field(precision=19, scale=4)
    name: str = field(max_length=100)

    @invariant.post  # Wrong! Use field parameter
    def price_must_be_positive(self):
        if self.price <= 0:
            raise ValidationError({"price": ["Price must be positive"]})

    @invariant.post  # Wrong! Use field parameter
    def name_must_not_be_too_long(self):
        if len(self.name) > 200:
            raise ValidationError({"name": ["Name too long"]})
```

**Good**:
```python
from decimal import Decimal

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError


class Product(Aggregate):
    # Field-level validation
    price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    sale_price: Decimal | None = field(
        precision=19, scale=4, min_value=Decimal("0.01"), default=None
    )
    name: str = field(max_length=200)

    # Invariants ONLY for cross-field business rules
    @invariant.post
    def sale_price_must_not_exceed_price(self):
        """Cross-field business rule."""
        if self.sale_price is not None and self.sale_price > self.price:
            raise ValidationError(
                {"_entity": ["Sale price cannot be higher than the price"]}
            )
```

## Relationship Mistakes

### Mistake 7: Forgetting part_of for Entities

**Problem**: Defining entity without associating with parent aggregate.

**Bad**:
```python
# fragment
class LineItem(Entity):  # ERROR! Missing part_of
    product_id: str = field(max_length=36)
    quantity: int
```

**Good**:
```python
class LineItem(Entity, part_of="Order"):  # Correct!
    product_id: str = field(max_length=36)
    quantity: int
```

### Mistake 8: Holding the Wrong Thing

**Problem**: Holding a child entity by its id, or annotating a field with another aggregate.

**Bad**:
```python
# fragment
class Order(Aggregate):
    # Wrong! LineItem is part of the Order aggregate, so hold the items
    line_item_ids: list[str] = field(default_factory=list)

class Order(Aggregate):
    # Wrong! Customer is a separate aggregate, so hold its id
    customer: Customer  # Raises IncorrectUsageError
```

**Good**:
```python
class Order(Aggregate):
    # Correct: a list of the entities in the same aggregate
    line_items: list["LineItem"] = field(default_factory=list)

    # Correct: the other aggregate's id
    customer_id: str

class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
```

A child entity needs no field for its parent. `item.order` and `item.order_id` work on every
line item that an order holds.

## Placement and Organization Mistakes

### Mistake 9: Adding Fields to Wrong Element

**Problem**: Putting fields in the wrong aggregate, entity, or value object.

**Bad**:
```python
# fragment
# Order details scattered
class Customer(Aggregate):
    name: str = field(max_length=100)
    # Wrong! Belongs to Order
    order_total: Decimal | None = field(precision=19, scale=4, default=None)
    # Wrong! Belongs to Order
    order_status: str | None = field(max_length=20, default=None)

# Aggregate for data that should be entity
class LineItem(Aggregate):  # Should be entity!
    product_id: str = field(max_length=36)
    quantity: int
```

**Good**:
```python
class Customer(Aggregate):
    name: str = field(max_length=100)
    # Order data belongs in Order aggregate

class LineItem(Entity, part_of="Order"):  # Correctly an entity
    product_id: str = field(max_length=36)
    quantity: int

class Order(Aggregate):
    customer_id: str  # Holds the Customer's id
    total: Money | None = None
    status: str | None = field(
        max_length=20, choices=["draft", "placed", "shipped"], default=None
    )
    line_items: list[LineItem] = field(default_factory=list)
```

## Field Configuration Mistakes

### Mistake 10: Missing Default Values

**Problem**: Making a field optional when it has a natural starting value.

**Bad**:
```python
# fragment
class Post(Aggregate):
    title: str = field(max_length=200)
    view_count: int | None = None  # None until something sets it
    status: str | None = field(max_length=20, default=None)  # None until something sets it
    is_published: bool | None = None  # None until something sets it
```

**Good**:
```python
class Post(Aggregate):
    title: str = field(max_length=200)
    view_count: int = 0  # Clear default
    status: str = field(max_length=20, default="draft")  # Clear default
    is_published: bool = False  # Clear default
```

## See Also

- [Field Types Guide](field-types.md): Choosing the right field type
- [Validation Strategies](validation.md): Validation approaches
- [Child Entities, Value Objects and Links](associations.md): Relationship patterns
- Complete examples in [assets/](../assets/)

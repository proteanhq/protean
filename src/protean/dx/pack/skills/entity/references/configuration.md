# Entity Configuration

You configure an entity with class keywords on its class statement: `class LineItem(Entity, part_of="Order")`.

## Configuration Options

### `part_of` (Required)

Associates the entity with an aggregate. This is the only required configuration option.

**Use a string reference to the aggregate** to avoid circular dependencies. A nested entity's `part_of` is its parent entity, as a class or a string (see [Nested Entities](nested-entities.md)).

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
    quantity: int
    unit_price: Decimal = field(precision=19, scale=4)
```

### Sharing fields through a base class

To share fields and behavior, declare a base class with `abstract=True`. Each concrete subclass is an entity. An abstract entity needs no `part_of`, gets no table and adds no `id` field. When the base holds a list of child entities, the child's `part_of` names a concrete entity or the aggregate. `domain.init()` raises `ConfigurationError` when it names the abstract base.

```python
class BaseLineItem(Entity, abstract=True):
    """Shared fields and behavior for line items. Not registered."""
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price


class ProductLineItem(BaseLineItem, part_of="Order"):
    """Concrete line item for products."""
    product_id: str
    product_name: str = field(max_length=200)


class ServiceLineItem(BaseLineItem, part_of="Order"):
    """Concrete line item for services."""
    service_id: str
    service_description: str
```

`ProductLineItem` and `ServiceLineItem` each get `quantity`, `unit_price`, and `subtotal` from the base class, plus their own `id` field.

**Important notes:**
- Declare the base with a class statement and `abstract=True`. A base without `abstract=True` becomes a real entity with its own table.
- The base class must subclass `Entity`. When a decorator builds the entity from a class with no `Entity` base, a plain mixin class contributes no fields.

### `auto_add_id_field`

Controls automatic ID field generation.

```python
# Default: auto_add_id_field=True
class GiftWrap(Entity, part_of="Order"):
    style: str = field(max_length=50)
    # Automatically gets 'id' field

# Disable auto ID generation
class NumberedItem(Entity, part_of="Order", auto_add_id_field=False):
    # Must provide your own identifier
    line_number: int = field(identifier=True)
    product_id: str = field(max_length=36)
```

**Important:**
- If disabled, you MUST provide a field with `identifier=True`
- Only one field can be marked as the identifier. Protean does not support composite keys.
- Use the `id` that Protean adds unless you have a strong business reason for a natural key such as `line_number`.

### Custom database models

`LineItem.meta_.schema_name` holds the snake-case version of
the class name (`line_item`). Protean builds a database model for every
entity. To set the table or collection name yourself, register your own model
against the entity with `class LineItemModel(DatabaseModel, part_of=LineItem)`.

Declare only the columns you want to control. Protean fills in the rest of the
entity's fields, including the foreign key back to the aggregate, and
`schema_name` on the database model sets the table name.

```python
import sqlalchemy as sa

from protean import DatabaseModel


class LineItemModel(DatabaseModel, part_of=LineItem, schema_name="order_items"):
    product_id = sa.Column(sa.Text)
```

**Important:**
- Declare the model with `class <Name>(DatabaseModel, part_of=<Entity>)`.
- Every column must match a field declared on the entity. A column for anything
  else is rejected at registration with `IncorrectUsageError`.
- Custom models are provider-specific (a SQLAlchemy model won't work with
  Elasticsearch).

## Configure through class keywords

Pass every option as a class keyword. An inner `class Meta:` on an entity raises `ConfigurationError`:

```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: str

    class Meta:  # Raises ConfigurationError
        limit = 50
```

Write it as `class LineItem(Entity, part_of="Order", limit=50)` instead.

## Testing Configuration

Read the applied options from the entity's `meta_`, and its fields with `declared_fields`:

```python
from protean.utils.reflection import declared_fields


def test_entity_configuration():
    """Test that entity configuration is applied correctly."""
    domain.init()

    # Verify configuration
    assert LineItem.meta_.schema_name == "line_item"
    assert LineItem.meta_.part_of is Order

    # Verify fields
    assert "id" in declared_fields(LineItem)
    assert "product_id" in declared_fields(LineItem)


test_entity_configuration()
```

## Related

- [Aggregates](../../aggregate/SKILL.md): Aggregate configuration options
- [Value Objects](../../value-object/SKILL.md): Value object configuration
- [Anti-patterns](./anti-patterns.md): Common configuration mistakes

# Entity Configuration

You configure an entity with class keywords on its class statement: `class LineItem(Entity, part_of="Order")`.

## Configuration Options

### `part_of` (Required)

Associates the entity with an aggregate. This is the only required configuration option.

**Use a string reference to the aggregate** to avoid circular dependencies. A nested entity's `part_of` is its parent entity, as a class or a string (see [Nested Entities](nested-entities.md)).

```python
from decimal import Decimal as D  # stdlib Decimal, aliased so it does not clash with the field

from protean import Aggregate, Domain, Entity
from protean.fields import Decimal, HasMany, Identifier, Integer, String, Text

domain = Domain()

class Order(Aggregate):
    customer_id: Identifier(required=True)
    line_items = HasMany("LineItem")

class LineItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
```

### Sharing fields through a base class

To share fields and behavior, declare a base class with `abstract=True`. Each concrete subclass is an entity. An abstract entity needs no `part_of`, gets no table and adds no `id` field. Keep association fields (`HasMany`, `HasOne`) on the concrete entities: the same association inherited by two entities fails `domain.init()` with `ConfigurationError`.

```python
class BaseLineItem(Entity, abstract=True):
    """Shared fields and behavior for line items. Not registered."""
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price


class ProductLineItem(BaseLineItem, part_of="Order"):
    """Concrete line item for products."""
    product_id: Identifier(required=True)
    product_name: String(required=True, max_length=200)


class ServiceLineItem(BaseLineItem, part_of="Order"):
    """Concrete line item for services."""
    service_id: Identifier(required=True)
    service_description: Text(required=True)
```

`ProductLineItem` and `ServiceLineItem` each get `quantity`, `unit_price`, and `subtotal` from the base class, plus their own `id` field.

**Important notes:**
- Declare the base with a class statement and `abstract=True`. A base without `abstract=True` becomes a real entity with its own table.
- The base class must subclass `Entity`. When a decorator builds the entity from a class with no `Entity` base, a plain mixin class contributes no fields.

### `auto_add_id_field`

Controls automatic ID field generation.

```python
# Default: auto_add_id_field=True
class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    # Automatically gets 'id' field

# Disable auto ID generation
class LineItem(Entity, part_of="Order", auto_add_id_field=False):
    # Must provide your own identifier
    line_number: Integer(required=True, identifier=True)
    product_id: String(required=True)
```

**Important:**
- If disabled, you MUST provide a field with `identifier=True`
- Only one field can be marked as the identifier. Protean does not support composite keys.
- Use the auto-generated `id` unless you have a strong business reason for a natural key such as `line_number`.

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
from protean import DatabaseModel, Entity

class LineItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    unit_price: Decimal(precision=19, scale=4, required=True)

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
    product_id: Identifier(required=True)

    class Meta:  # Raises ConfigurationError
        limit = 50
```

Write it as `class LineItem(Entity, part_of="Order", limit=50)` instead.

## Testing Configuration

Read the applied options from the entity's `meta_`, and its fields with `declared_fields`:

```python
from protean import Entity
from protean.utils.reflection import declared_fields

class LineItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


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

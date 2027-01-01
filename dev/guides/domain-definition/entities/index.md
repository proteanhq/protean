# Entities

DDD CQRS ES

Here is how to declare an entity inside an aggregate, enforce its rules, save it and convert it from a value object. To learn what an entity is and why its aggregate controls it, see [Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md).

## Declare an entity

Subclass `Entity`, and name its aggregate with `part_of`:

```
import datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
```

An Entity has to be associated with an Aggregate. When `domain.init()` registers an entity declared with no `part_of`, it raises `IncorrectUsageError`:

```
protean.exceptions.IncorrectUsageError: Entity `Comment` needs to be associated with an Aggregate
```

An Entity cannot directly enclose an Aggregate. Trying to do so will throw `IncorrectUsageError`.

However, entities *can* enclose other entities by naming them in a field's annotation, as [Link an entity to its parent](#associations) shows.

The [`Entity`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#entity) reference lists each option. A class statement such as `class LineItem(Entity, part_of=Order):` takes an option as a class keyword.

## Declare indexes

Pass `indexes` a list of [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) objects for the entity's own table, as on an aggregate:

```
from protean import Index


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    line_items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku: str | None = field(max_length=64, default=None)
    quantity: int | None = None
```

[Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) gives the steps for each kind of index.

## Write the database model yourself

Protean builds the entity's database model from its fields. To control the mapping yourself, declare your own model as `class <Model>(DatabaseModel, part_of=<Entity>):`, as described in [Database Models](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md).

## Share fields through a base class

To share fields and behavior between entities, declare a base class with `abstract=True` and declare each concrete subclass on the `Entity` base with `part_of`:

```
from protean import Entity
from protean.utils.reflection import declared_fields


class BaseLineItem(Entity, abstract=True):
    quantity: int = field(min_value=1)
    unit_price: decimal.Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class ProductLineItem(BaseLineItem, Entity, part_of=Order):
    sku: str = field(max_length=64)


print(list(declared_fields(ProductLineItem)))
# ['quantity', 'unit_price', 'sku', 'id']
```

An abstract entity needs no `part_of` and gets no table of its own. Creating an instance of it raises `NotSupportedError`. The class statement adds no `id` field to the base, so each concrete subclass gets its own `id` after its own fields.

## Raise an event from an entity

An entity can call `raise_()`, and Protean registers the event on the aggregate root, as [Raise an event from an entity](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#raising-events-from-entities) shows.

## Enforce an invariant

Entities support the same invariant mechanism as aggregates. Use `@invariant.post` to enforce rules that must always hold:

```
from protean.exceptions import ValidationError


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None

    @invariant.post
    def quantity_must_be_positive(self):
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError({"quantity": ["Quantity must be positive"]})
```

Protean first checks an entity's `post` invariants when the entity joins its aggregate. While the aggregate holds the entity, it checks the entity's `pre` and `post` invariants on every later change in the aggregate. An entity you build on its own runs its field checks and status transitions only. Entity invariants work alongside aggregate-level invariants. Both must pass for the aggregate cluster to be in a valid state. See [Build an entity before its aggregate](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#entities-built-on-their-own) for details.

## Compute a default from other fields

Compute a default that depends on other fields in a factory classmethod, by the rule in [Compute a default from other fields](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#defaults-from-other-fields) in the aggregates guide:

```
import decimal


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int = 1
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    line_total: decimal.Decimal | None = field(precision=19, scale=4, default=None)

    @classmethod
    def for_product(
        cls,
        product_name: str,
        unit_price: decimal.Decimal,
        quantity: int = 1,
        line_total: decimal.Decimal | None = None,
    ) -> "OrderItem":
        if line_total is None:
            line_total = quantity * unit_price
        return cls(
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
            line_total=line_total,
        )
```

`OrderItem.for_product(product_name="Widget", quantity=3, unit_price=Decimal("2.5"))` sets `line_total` to `Decimal("7.5")`.

## Save an entity

Save the aggregate through its repository. The save stores the aggregate's entities in the same transaction:

```
# fragment
domain.init()

with domain.domain_context():
    order = Order(number="ORD-1", items=[OrderItem(product_name="Widget", quantity=2)])

    repo = domain.repository_for(Order)
    repo.add(order)  # Persists the order AND all its OrderItems
```

## Build an entity from a value object

When commands and events carry entity data as value objects (see [Carry entity data in a value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects)), use the `from_value_object()` classmethod to convert them back:

```
class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None




from protean import current_domain, handle


class OrderItemValueObject(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


class PlaceOrder(Command, part_of=Order):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItemValueObject] = field(default_factory=list)


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(number=command.number, items=items)
        current_domain.repository_for(Order).add(order)
```

The conversion itself needs no handler. With `OrderItem` as defined above:

```
# fragment
class OrderItemData(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


domain.init()

with domain.domain_context():
    data = OrderItemData(product_name="Widget", quantity=2)
    item = OrderItem.from_value_object(data)
    print(item.product_name, item.quantity)  # Widget 2
```

`from_value_object()` calls `vo.to_dict()` and constructs an entity instance. Protean strips identity fields with `None` values, so the auto-generated defaults apply. This means each converted entity gets a fresh identity rather than failing validation.

## Link an entity to its parent

Entities can enclose other entities within them, similar to aggregates. Annotate a field with the child entity, such as `Shipment | None`, or with a list of it, such as `list[OrderItem]`. Protean adds the link from each entity back to its parent.

### Read the parent from an entity

When an entity is associated with an aggregate, Protean automatically adds a field that holds the parent object and a field that holds the parent's identity:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Automatically gets: order, the parent Order object
    # Automatically gets: order_id, a shadow field holding the order's id


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(default_factory=list)
```

### Rename the shadow field

The shadow field is the attribute that holds the parent's identity. Name it with `via` on the aggregate's field:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Creates shadow field 'parent_order_id' instead of 'order_id'


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(via="parent_order_id", default_factory=list)
```

The added link points to the entity's parent: the aggregate root, or the parent entity when the entity is nested. To link to a different aggregate, store its identity in a field of its own.

### Navigate from an entity to its aggregate

The added fields enable navigation from child entities back to their parent aggregate:

```
# fragment
with domain.domain_context():
    # Access parent aggregate from entity
    order_item = order.items[0]
    # The Order object
    parent_order = order_item.order  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Order's ID value
    order_id = order_item.order_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
```

[Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) gives the steps for changing, moving and limiting child entities. [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md) lists every option.

## Common errors

The [errors table](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#entity-errors) lists the common exceptions from declaring, building or changing an entity. [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation) lists the errors that an invalid declaration raises.

______________________________________________________________________

See also

**Concept overview:** [Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md): What entities are and how they relate to aggregates.

**Decision guidance:** [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): When to use an entity vs. an aggregate vs. a value object.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Enforcing business rules on entities and aggregates.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How entities raise events through their aggregate root.
- [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md): Full relationship and association documentation.

**Patterns:**

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Drawing the right boundaries between aggregates and entities.
- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Named methods for controlled mutation.

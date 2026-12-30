# Entities

DDD CQRS ES

Aggregates cluster multiple domain elements together to represent a concept. They are usually composed of two kinds of elements - those with unique identities (**Entities**) and those without (**Value Objects**).

Entities represent unique objects in the domain model just like Aggregates, but they don't own the lifecycle of other objects. Just like Aggregates, Entities are identified by unique identities that remain the same throughout their life. Their attributes or values do not define them. For example, a passenger in the airline domain is an Entity. The passenger's identity remains the same across multiple seat bookings, even if her profile information (name, address, etc.) changes over time.

Note

In Protean, Aggregates are actually entities that have taken on the additional responsibility of managing the lifecycle of one or more related entities.

## Definition

An Entity is a class that subclasses `Entity`:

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

However, entities *can* enclose other entities using `HasOne` and `HasMany` relationships, as described in the [Associations](#associations) section below.

## Configuration

The [`Entity`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#entity) reference lists each option. A class statement such as `class LineItem(Entity, part_of=Order):` takes an option as a class keyword. An inner `class Meta:` raises `ConfigurationError`.

### `indexes`

Declares indexes for the entity's own table, using the same [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) declarations as aggregates:

```
from protean import Index


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    line_items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku: str | None = field(max_length=64, default=None)
    quantity: int | None = None
```

See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) for the full workflow.

## Custom Database Models

Protean builds the entity's database model from its fields. To control the mapping yourself, declare your own model as `class <Model>(DatabaseModel, part_of=<Entity>):`, as described in [Database Models](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md).

## Sharing Fields Through a Base Class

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

## Entity Lifecycle

Protean tracks the lifecycle state of every entity instance internally. The state determines what happens when the aggregate is persisted:

| State         | Property              | Meaning                                                                                                        |
| ------------- | --------------------- | -------------------------------------------------------------------------------------------------------------- |
| **New**       | `_state.is_new`       | Freshly constructed, not yet persisted. Inserted when the aggregate is next persisted with `repository.add()`. |
| **Persisted** | `_state.is_persisted` | Loaded from or saved to the database. No pending changes.                                                      |
| **Changed**   | `_state.is_changed`   | Modified since last persistence. Updated when the aggregate is next persisted with `repository.add()`.         |
| **Destroyed** | `_state.is_destroyed` | Marked for deletion. Deleted when the aggregate is next persisted with `repository.add()`.                     |

State transitions happen automatically. You don't need to set the state yourself. Creating an entity marks it as *new*; modifying an attribute marks it as *changed*; removing it from a collection marks it as *destroyed*; persisting the aggregate marks surviving entities as *persisted*.

## Raising Events from Entities

An entity can call `raise_()`, and Protean registers the event on the aggregate root, as [Raising Events from Entities](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#raising-events-from-entities) shows.

## Invariants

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

Protean first checks an entity's `post` invariants when the entity joins its aggregate. While the aggregate holds the entity, it checks the entity's `pre` and `post` invariants on every later change in the aggregate. An entity you build on its own runs its field checks and `Status` transitions only. Entity invariants work alongside aggregate-level invariants. Both must pass for the aggregate cluster to be in a valid state. See [Entities Built on Their Own](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#entities-built-on-their-own) for details.

## Defaults from other fields

Compute a default that depends on other fields in a factory classmethod, by the rule in [Defaults from other fields](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#defaults-from-other-fields) in the aggregates guide:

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

## Persistence

Entities are always persisted as part of their parent aggregate's transaction. On every provider, each entity type gets its own table or index, with a reference back to its parent. The repository saves each entity through the entity's own repository, and a `HasMany` field loads its entities with a query on that table or index.

You never persist an entity directly, always persist through the aggregate's repository:

```
# fragment
domain.init()

with domain.domain_context():
    order = Order(number="ORD-1", items=[OrderItem(product_name="Widget", quantity=2)])

    repo = domain.repository_for(Order)
    repo.add(order)  # Persists the order AND all its OrderItems
```

## Constructing from Value Objects

When commands and events carry entity data as value objects (see [Projecting Entities into Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects)), use the `from_value_object()` classmethod to convert them back:

```
from protean import handle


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
        domain.repository_for(Order).add(order)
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

## Associations

Entities can enclose other entities within them using `HasOne` and `HasMany` relationships, similar to aggregates. Additionally, entities automatically receive `Reference` fields that establish inverse relationships to their parent aggregate.

### Automatic Reference Fields

When an entity is associated with an aggregate, Protean automatically creates a `Reference` field that points back to the parent:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Automatically gets: order = Reference(Order)
    # Automatically gets: order_id, a shadow field holding the order's id


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(default_factory=list)
```

### Renaming the Shadow Field

The shadow field of a `Reference` is the attribute that holds the parent's identity. Name it with `via` on the aggregate's field:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Creates shadow field 'parent_order_id' instead of 'order_id'


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(via="parent_order_id", default_factory=list)
```

A `Reference` field points to the entity's parent: the aggregate root, or the parent entity when the entity is nested. To link to a different aggregate, store its identity in a field of its own.

### Navigation Between Entities

Reference fields enable navigation from child entities back to their parent aggregate:

```
# fragment
with domain.domain_context():
    # Access parent aggregate from entity
    order_item = order.items[0]
    parent_order = order_item.order  # Order object
    order_id = order_item.order_id  # Order's ID value
```

For comprehensive relationship documentation, see [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) and [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md).

## Common Errors

| Exception             | When it occurs                                                                                                              |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | Entity defined without `part_of`; every entity must be associated with an aggregate.                                        |
| `IncorrectUsageError` | Entity's `part_of` names a class that is neither an aggregate nor an entity.                                                |
| `ValidationError`     | Field validation fails during construction (e.g. missing `required` field). Contains a `messages` dict.                     |
| `ValidationError`     | An `@invariant.post` check on the entity fails when the entity joins its aggregate, or on a later change in that aggregate. |
| `ConfigurationError`  | An unknown option is passed as a class keyword on the `Entity` base, or the entity declares an inner `class Meta:`.         |
| `ConfigurationError`  | Entity raises an event not associated with its aggregate root (`part_of` mismatch).                                         |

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

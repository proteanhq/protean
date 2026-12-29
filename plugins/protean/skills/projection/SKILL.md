---
name: projection
description: Define a Protean projection (read model), a denormalized, query-optimized data structure used on the read side of CQRS. Projections are closer to the database than domain aggregates and can be stored in either a database (provider) or cache (e.g., Redis). They hold simple types (str, int, float, Decimal, datetime, etc.) and value objects (passed as one object and stored in one column per inner field), but no entity and no aggregate. Every projection has exactly one identifier field, and gets an added `id` when it declares none. Projections are populated by projectors in response to domain events. Use when you need to define a read model, create a query-optimized view, build a denormalized data structure, define a CQRS read side schema, or when the user asks to "create a projection", "define a read model", "add a query view", "build a denormalized view", "create a CQRS projection", or "define a read-optimized model".
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - PROJECTION_WITHOUT_PROJECTOR
    - UNSOURCED_PROJECTION_FIELD
    - USAGE_NOT_A_PROJECTION
---

# Projection

A projection is a read model: a flat record shaped for one query and filled by a projector from domain events. This skill defines projections: fields, storage options and querying.

## How projections differ from aggregates

| Aspect | Aggregate | Projection |
|--------|-----------|------------|
| **Purpose** | Enforce business rules (write side) | Optimized for querying (read side) |
| **Field types** | Simple types, value objects and child entities | Simple types and value objects |
| **Data shape** | Normalized, bounded by consistency boundary | Denormalized, flattened for query efficiency |
| **Populated by** | Commands and domain logic | Projectors consuming domain events |
| **Storage** | Database via repository | Database (provider) or cache |
| **Base class** | `Aggregate` | `Projection` |
| **Identity** | Auto-generated `id` or custom | Declares at most one `identifier=True` field, and gets the added `id` when it declares none |

## Basic structure

```python
from datetime import datetime
from decimal import Decimal

from protean import Domain, Projection
from protean.fields import field

domain = Domain()

class ProductInventory(Projection):
    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    description: str | None = None
    price: Decimal = field(precision=19, scale=4)
    stock_quantity: int = 0
    last_updated: datetime | None = None
```

## Key rules

1. **Exactly one identifier field**: A projection declares at most one field with `identifier=True`, and a second one raises `NotSupportedError` except on an abstract projection. A non-abstract projection that declares none gets an added `id` field as its identifier. A field named `id` must carry `identifier=True`
2. **No entity and no aggregate**: A field that names one raises `IncorrectUsageError` when the class statement runs. A quoted name that is not defined yet raises at `domain.init()`. Simple types, lists, dicts and value objects are allowed. Pass a value object as one object, such as `address=Address(...)`. The database stores it in one column per inner field (e.g. `address_street`, `address_city`)
3. **Subclass `Projection`**: The domain registers `class MyProjection(Projection)` at `init()`
4. **Projections are denormalized**: Flatten nested/related data into simple fields
5. **Default provider is "default"**: Uses the default database provider unless overridden
6. **Cache overrides database**: When both `cache` and `database` are specified, `cache` takes precedence
7. **Default query limit is 100**: Can be overridden; set to `None` or negative for unlimited
8. **Schema name auto-derived**: Defaults to underscore-cased class name (e.g., `ProductInventory` -> `product_inventory`)
9. **Identifier values are immutable**: Once set, the identifier field cannot be changed
10. **The caller passes the identifier**: `field(identifier=True)` takes no `default`, and it is required unless it has a `default_factory`. `auto(identifier=True)` generates a value when the caller passes none (a UUID by default), the same as on an aggregate. Take the identifier from the event in a projector, so a rebuild writes the same row

## Projection options

| Option | Default | Purpose |
|--------|---------|---------|
| `database` | `"default"` | Database provider for storing projection data |
| `cache` | `None` | Cache provider (e.g., `"redis"`); overrides `database` when set |
| `order_by` | `()` | Default ordering for query results |
| `limit` | `100` | Default query result limit; `None` for unlimited |
| `abstract` | `False` | If `True`, projection is an abstract base class |
| `externally_populated` | `False` | Set `True` when a subscriber or event handler fills the projection. `check` then skips `PROJECTION_WITHOUT_PROJECTOR` and `UNSOURCED_PROJECTION_FIELD` for it |

To control the database mapping, declare your own model with
`class MyModel(DatabaseModel, part_of=...)`. See
[Custom database models](references/configuration-options.md).

## Supported field types

Annotate a projection field with a type such as these:

| Data | Annotation | Example |
|------|------------|---------|
| Identifier | `str` | `user_id: str = field(identifier=True, max_length=36)` |
| Text | `str` | `name: str = field(max_length=100)` |
| Whole number | `int` | `count: int = 0` |
| Money | `Decimal` | `price: Decimal = field(precision=19, scale=4)` |
| Measurement | `float` | `rating: float = 0.0` |
| True or false | `bool` | `active: bool = True` |
| Date and time | `datetime` | `created_at: datetime` |
| Date | `date` | `birth_date: date` |
| Time of day | `time` | `opens_at: time` |
| Duration | `timedelta` | `delivery_time: timedelta` |
| Binary data | `bytes` | `thumbnail: bytes` |
| A UUID | `UUID` | `tracking_id: UUID` |
| One of a fixed set | An `Enum` class | `status: OrderStatus` |
| A collection | `list`, `set` or `dict` | `tags: list[str] = field(default_factory=list)` |
| Value object | The value object class | `shipping_address: Address` |

Pass and read the value object as one object, as in `view.shipping_address.city`. The database stores it in one column per inner field (`shipping_address_street`, `shipping_address_city`, ...), and a repository filter names an inner field by its path, as in `filter(shipping_address__city="Pune")`. A column name in a filter, as a keyword or as an attribute raises an error.

## Quick example: Database-backed projection

```python
# fragment
from protean import DatabaseModel, Projection


class ProductInventory(Projection, database="postgres"):
    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    stock_quantity: int = 0

class ProductInventoryModel(
    DatabaseModel,
    part_of=ProductInventory,
    schema_name="product_inventory",
):
    pass
```

## Quick example: Cache-backed projection

```python
# fragment
class ActiveSession(Projection, cache="redis"):
    session_id: str = field(identifier=True, max_length=36)
    user_id: str
    email: str = field(max_length=254)
```

## Quick example: Custom query limit and ordering

```python
class UserDirectory(Projection, order_by=("last_name",), limit=50):
    user_id: str = field(identifier=True, max_length=36)
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    email: str = field(max_length=254)
```

## Quick example: Projection with a factory classmethod

```python
from enum import Enum


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"

class Building(Projection):
    building_id: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None

    @classmethod
    def build(
        cls,
        building_id: str,
        name: str,
        floors: int,
        status: BuildingStatus | None = None,
    ) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE
            else:
                status = BuildingStatus.WIP
        return cls(building_id=building_id, name=name, floors=floors, status=status)
```

A field whose default depends on other fields gets its value in a factory classmethod named after the domain action. The factory computes the value only when the argument is `None`, so a value the caller passed stays, `0` and `""` included. It returns `cls(...)`, and field validation checks the computed value like any other argument. Protean calls no method after initialization to fill in values.

## Querying read models

Projections are queried through the same repository interface as aggregates:

```python
repo = domain.repository_for(ProductInventory)

# Flat COUNT without loading rows
low_stock = repo.query.filter(stock_quantity__lt=10).count()

# isnull lookup: records where a field is / isn't set
never_updated = repo.query.filter(last_updated__isnull=True).all().items

# Fetch items without the separate total-count round-trip
page = repo.query.filter(stock_quantity__lt=10).all(with_total=False).items
```

See the `repository` skill for the full querying surface (filtering, ordering,
pagination, Q objects).

`view_for()` and `connection_for()` operate on projections only; passing a
non-projection element (an aggregate, say) raises `IncorrectUsageError` with the code
`USAGE_NOT_A_PROJECTION`.

## Common mistakes

### Holding an aggregate or an entity

```python
# fragment
class OrderView(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer: Customer | None = None  # Wrong!
    items: list[OrderItem] = field(default_factory=list)  # Wrong!
```

The class statement raises `IncorrectUsageError`:

```text
Field `customer` of `OrderView` names the aggregate `Customer`. A projection holds no entity or aggregate. Declare a value object with the fields `OrderView.customer` needs, and use it as the type.
```

Flatten related data into simple fields instead:

```python
class OrderView(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    customer_email: str | None = field(max_length=254, default=None)
    item_count: int | None = None
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_zip: str | None = field(max_length=100, default=None)
```

### No database and no cache

```python
# fragment
class MyProjection(Projection, database=None, cache=None): ...  # Wrong!
```

Instead: Always have at least a database or a cache

### No projector to populate it

A projection with no projector is never populated, so queries against it always return empty. `check` reports this as `PROJECTION_WITHOUT_PROJECTOR`. Add a projector for the projection, or set `externally_populated=True` if a subscriber fills it instead.

### Field the projector never writes

A projection field renders as a dead column when no projector handler writes it and it is not a `@computed` field. `check` reports this as `UNSOURCED_PROJECTION_FIELD`. Write the field from the projector handler for the event that carries it, or drop the field.

## Detailed references

### Core Concepts
- [Basic Projection](references/basic-projection.md): Defining a simple projection with field types
- [Configuration Options](references/configuration-options.md): Provider, cache, database model, limit, and order_by
- [Persistence & Querying](references/persistence-querying.md): Persisting and querying projection data
- [Field Type Restrictions](references/field-type-restrictions.md): Which field types are allowed, and why entities and aggregates are not
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete Examples
- [Simple Projection](assets/projection_simple/domain.py): Basic projection with identifier and fields
- [Projection with Options](assets/projection_with_options/domain.py): Custom provider, schema, limit, ordering
- [Projection with Defaults](assets/projection_with_defaults/domain.py): Projection with derived defaults set in factory classmethods
- [Projection Persistence](assets/projection_persistence/domain.py): Persisting and querying projections
- Field Validation, one domain per case:
  - [Value object field](assets/projection_field_validation/value_object_field/domain.py): a projection accepts a value object
  - [Aggregate field](assets/projection_field_validation/reference_field/domain.py): a field that names an aggregate raises `IncorrectUsageError`
  - [Entity field](assets/projection_field_validation/has_one_field/domain.py): a field that names an entity raises `IncorrectUsageError`

### Related Skills
- `projector`: Projectors populate projections from domain events
- `aggregate`: Aggregates are the write-side counterpart to projections
- `event`: Events are the bridge between aggregates and projections
- [CQRS](https://docs.proteanhq.com/concepts/architecture/cqrs/): Projections implement the query side of CQRS

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports

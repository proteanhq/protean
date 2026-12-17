# Projection Configuration Options

## Overview

Pass options as class keywords: `class MyProjection(Projection, database="postgres")`.

## Storage options

### Database provider (default)

By default, projections use the `"default"` database provider:

```python
class ProductInventory(Projection):  # Uses database="default"
    product_id: Identifier(identifier=True)
    name: String(required=True)
```

Specify a custom provider:

```python
# fragment
class ProductInventory(Projection, database="postgres"):
    product_id: Identifier(identifier=True)
    name: String(required=True)
```

### Cache provider

Use a cache instead of a database:

```python
# fragment
class ActiveSession(Projection, cache="redis"):
    session_id: Identifier(identifier=True)
    user_id: Identifier(required=True)
```

**Important**: When both `cache` and `database` are specified, `cache` takes precedence and `database` is set to `None`. A projection connects to only one data source.

### No database or cache

Declaring both as `None` raises `NotSupportedError`, message "MyProjection projection needs to have either a database or a cache provider":

```python
# fragment
class MyProjection(Projection, database=None, cache=None): ...
```

## Schema options

### Custom database models

`ProductInventory.meta_.schema_name` holds the
underscore-cased class name (`product_inventory`)
and is **not inherited** by subclasses: each subclass gets its own derived
name.

Protean builds a database model for every projection. To set the table or
collection name yourself, declare your own model with
`class MyModel(DatabaseModel, part_of=..., schema_name=...)`. Declare only the
columns you want to control; Protean fills in the rest of the projection's
fields.

```python
from sqlalchemy import Column, Text
from protean import DatabaseModel, Projection

class CustomInventoryModel(
    DatabaseModel,
    part_of=ProductInventory,
    schema_name="inventory",
):
    name = Column(Text)
```

## Query options

### limit

Default query result limit, `100` unless set:

```python
class UserSummary(Projection, limit=50):  # Limit to 50 results
    user_id: Identifier(identifier=True)

class FullReport(Projection, limit=None):  # No limit (unlimited)
    report_id: Identifier(identifier=True)

class AnotherReport(Projection, limit=-1):  # Negative values treated as None (unlimited)
    report_id: Identifier(identifier=True)
```

### order_by

Default ordering for query results:

```python
class UserDirectory(Projection, order_by=("last_name",)):
    user_id: Identifier(identifier=True)
    first_name: String(max_length=50)
    last_name: String(max_length=50)
```

Order_by can be overridden in subclasses.

## Check options

### externally_populated

Set it to `True` when a subscriber or event handler fills the projection, for example from another domain's messages. `check` then skips `PROJECTION_WITHOUT_PROJECTOR` and `UNSOURCED_PROJECTION_FIELD` for the projection.

```python
class ExchangeRate(Projection, externally_populated=True):
    currency_code: Identifier(identifier=True)
    rate: Float()
```

The option changes only what `check` reports. Storage and querying work the same.

## Abstract projections

An abstract projection is a base class that is not registered as a concrete projection:

```python
class BaseView(Projection, abstract=True):
    age: Integer(default=5)
    # No identifier field required for abstract projections

class ConcreteView(BaseView):
    view_id: Identifier(identifier=True)
    name: String()
```

A subclass of an abstract projection is a concrete projection unless it sets `abstract=True` itself. It inherits the base's fields, so `ConcreteView` has `age`, `view_id` and `name`.

Instantiating an abstract projection raises `NotSupportedError` ("BaseView class has been marked abstract and cannot be instantiated").

## Complete example

See [projection_with_options/domain.py](../assets/projection_with_options/domain.py) for a complete, runnable example.

## Related

- [Basic Projection](basic-projection.md): Defining projections
- [Persistence & Querying](persistence-querying.md): Persisting and querying
- [Anti-patterns](anti-patterns.md): Common mistakes

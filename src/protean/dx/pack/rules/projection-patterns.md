---
description: Projection patterns: no entity or aggregate fields, projector wiring, and read model rules
globs: "**/*.py"
---

# Projection Patterns

## No Entity or Aggregate Fields

Annotate a projection field with a basic type such as `str`, `int`, `Decimal` or
`datetime`, an Enum class, a list, set or dict, or a value object. A value object
is stored in one column per field. A field annotated with an entity or an
aggregate raises `IncorrectUsageError`:

```python
from datetime import datetime
from decimal import Decimal


class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    item_count: int | None = None
    placed_at: datetime | None = None
```

## Projectors Use `@on`, Not `@handle`

Projectors use the `@on` decorator imported from `protean.core.projector`:

```python
from protean import Projection, Projector
from protean.core.projector import on

class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummary,
    stream_categories=[Order.meta_.stream_category],
):
    @on(OrderPlaced)
    def on_order_placed(self, event):
        ...
```

## Projector Configuration

Projectors require both `projector_for` (the projection class) and either `aggregates`
or `stream_categories` (the event sources):

```python
# Single aggregate source
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    ...

# Multiple aggregate sources (cross-aggregate projection)
class DashboardProjector(
    Projector,
    projector_for=DashboardView,
    stream_categories=[Order.meta_.stream_category, Payment.meta_.stream_category],
):
    ...
```

## Must Have an Identifier

Every projection has exactly one identifier. A projection declares at most one field with `identifier=True`. When it declares none, Protean adds a field named `id` as its identifier. An abstract projection declared with the class keyword (`class Base(Projection, abstract=True):`) gets no added `id`. A `Projection` subclass registered with `abstract=True` keeps the added `id`. A field named `id` is always the identifier, so declare it with `identifier=True` or rename it.

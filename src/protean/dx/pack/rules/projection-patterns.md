---
description: Projection patterns: no association fields, projector wiring, and read model rules
globs: "**/*.py"
---

# Projection Patterns

## No Association Fields

Projections take basic field types (`String`, `Integer`, `Float`, `Decimal`,
`Identifier`, `DateTime`, `Boolean`, `Text`, `Date`, `Auto`) and `ValueObject`
fields. A `ValueObject` field is stored as flattened shadow fields.
`Reference`, `HasOne` and `HasMany` are rejected:

```python
class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String()
    total_amount = Decimal(precision=19, scale=4)
    item_count = Integer()
    placed_at = DateTime()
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

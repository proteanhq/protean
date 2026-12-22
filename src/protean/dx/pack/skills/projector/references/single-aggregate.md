# Single-Aggregate Projector

A single-aggregate projector listens to the events of one aggregate and keeps a projection of that aggregate's data. It is the most common projector. The SKILL.md "Basic structure" example is the full pattern: `ProductInventoryProjector` builds `ProductInventory` records from `Product` events.

## The projection

A projection has exactly one identifier. `ProductInventory` declares `product_id` with `identifier=True`. A projection that declares no identifier gets an added `id` field as its identifier.

## How aggregates derive stream categories

When you pass `aggregates=[Product]`, Protean derives the stream category from `Product.meta_.stream_category`. This is equivalent to:

```python
# fragment
class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    stream_categories=[Product.meta_.stream_category],
):
    ...
```

Prefer `aggregates` unless you need to name the streams yourself.

## Complete example

See [projector_single_aggregate/domain.py](../assets/projector_single_aggregate/domain.py) for a complete, runnable example.

## Related

- [Cross-Aggregate Projector](cross-aggregate.md): Projector listening to multiple aggregates
- [Multiple Projectors](multiple-projectors.md): Multiple projectors for the same events
- [Anti-patterns](anti-patterns.md): Common mistakes to avoid
- `projection`: Defining projections
- `event`: Events that projectors consume

---
section: true
order: 380
checklist: migrate-data
---
## A child with a `Reference` to another class gains a parent link

Before 0.19, a child entity that declared a `Reference` to any class got no link
to its parent. In 0.19, Protean adds the parent object and the link to every child.
In this example, `OrderItem` now has an `order` attribute and stores the link
`order_id`. When an annotated field of `Order`, such as `items: list[OrderItem]`,
holds the child, `OrderItem` cannot declare a field named `order` or `order_id`.
`domain.init()` raises `IncorrectUsageError` for it.

```python
# fragment
# Before
class OrderItem(Entity, part_of=Order):
    warehouse = Reference(Warehouse)


# After
class OrderItem(Entity, part_of=Order):
    warehouse_id: str | None = None
```

Add the link column, such as `order_id`, to the child's table before you
deploy. On a SQL database, `protean db migrate -m "..."` writes the migration.

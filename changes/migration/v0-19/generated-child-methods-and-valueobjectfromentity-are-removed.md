---
section: true
order: 550
checklist: migrate-data
---
## Generated child methods and `ValueObjectFromEntity` are removed

An aggregate or entity with a child list no longer gets the methods
`add_<field>()`, `remove_<field>()`, `get_one_from_<field>()` and
`filter_<field>()`. A call to one raises `AttributeError`. The `HasMany` field
object loses `add()`, `remove()`, `get()` and `filter()` too. Replace a call such as
`field_obj.add(order, item)` with the list call in the table below. Importing
`value_object_from_entity` from `protean` or `ValueObjectFromEntity` from
`protean.fields` raises `ImportError`.

[`protean upgrade`](../../reference/cli/upgrade.md#child-methods-and-value-objects-made-from-an-entity)
rewrites the uses that it can resolve. Change each other use by hand:

| 0.18 | 0.19 |
| --- | --- |
| `order.add_items(item)` | `order.items.append(item)` |
| `order.add_items([first, second])` | `order.items.extend([first, second])` |
| `order.add_items([])`, which removed every child | `order.items.clear()` |
| `order.remove_items(item)` | `order.items.remove(item)` |
| `order.remove_items([first, second])` | One `order.items.remove(...)` for each child, inside `with atomic_change(order):` |
| `order.get_one_from_items(sku="pen")` | `next(item for item in order.items if item.sku == "pen")` |
| `order.filter_items(sku="pen")` | `[item for item in order.items if item.sku == "pen"]` |
| `ValueObjectFromEntity(OrderItem)` or `value_object_from_entity(OrderItem)` | A value object class that declares the fields the message carries |

Before:

```python
# fragment
class Order(Aggregate):
    items = HasMany("OrderItem")

    def replace(self, sku: str, quantity: int) -> None:
        self.remove_items(self.get_one_from_items(sku=sku))
        self.add_items(OrderItem(sku=sku, quantity=quantity))

    def large_items(self) -> list["OrderItem"]:
        return [item for item in self.filter_items() if item.quantity >= 10]


class PlaceOrder(Command, part_of=Order):
    items = List(content_type=ValueObjectFromEntity(OrderItem))
```

After:

```python
--8<-- "reference/migration/v0-19/003/domain.py:after"
```

The `id` line is optional. It declares the identifier that Protean adds, so that a
type checker finds `order.id`.

[`from_value_object()`](../../reference/domain-elements/object-model.md#from_value_object) still builds an
entity from a value object.

### Differences between the old methods and the list calls

- **Adding a child twice**: `append` and `extend`
  [raise `IncorrectUsageError`](../../reference/fields/association-fields.md#list-operations). Change the held
  child in place, or remove it first.
- **Removing a child the list does not hold**: `remove` raises `ValueError`.
  `remove_<field>()` ignored such a child.
- **Finding a child**: `next(...)` raises `StopIteration` when no child matches,
  and returns the first of several matches. `get_one_from_<field>()` raised
  `ObjectNotFoundError` and `TooManyObjectsError`.
- **Several changes**: Each list call runs the invariants. Wrap changes that pass
  only as a whole in `atomic_change(order)`.
- **A method of your own with one of these names**: Your `add_items()` now runs.
  In 0.18, the generated method replaced it.
- **An undeclared attribute whose name starts with `add_`, `remove_`,
  `get_one_from_` or `filter_`**: Assigning one, such as
  `self.filter_cache = {}`, raises `pydantic.ValidationError`, as it does for any
  other undeclared name. In 0.18, the assignment worked on every aggregate and
  entity. Declare a field, or a private attribute with Pydantic's `PrivateAttr`,
  such as `_filter_cache: dict = PrivateAttr(default_factory=dict)`.
- **An `@apply` method of an old event**: Rewrite `self.add_items(...)` as
  `self.items.append(...)` also when `items` is in `reserved`. During replay,
  [a reserved name ignores the new call](../../reference/compatibility/index.md#evolution-aware-classification)
  and raises `AttributeError` for `self.add_items`.

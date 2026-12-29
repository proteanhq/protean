# Migration Guide

How to safely migrate from primitive fields to value objects in a running system.

## Step-by-step

### 1. Add the value object class

Create the VO in a shared location if used across aggregates, or alongside the aggregate if used only once.

```python
from decimal import Decimal


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")
```

### 2. Add the new VO field alongside old fields

Don't remove the old fields yet. Add the new field in parallel. Name it `order_total`, because a `Money` field named `total` stores its amount in the column `total_amount`, which the old field uses:

```python
from decimal import Decimal

from protean.fields import field


class Order(Aggregate):
    # Old fields (keep temporarily)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    total_currency: str = field(max_length=3, default="USD")
    # New field
    order_total: Money | None = None
```

### 3. Update write paths

Change all methods that set the primitive fields to also set the VO field:

```python
def place(self, items):
    calculated = sum(i.price * i.qty for i in items)
    self.total_amount = calculated  # Old (keep)
    self.order_total = Money(amount=calculated)  # New
```

### 4. Update read paths

Change all code that reads primitive fields to read from the VO:

```python
# fragment
# Before
if order.total_amount > MAX_ORDER:
    ...

# After
if order.order_total.amount > MAX_ORDER:
    ...
```

### 5. Verify with tests

Run the full test suite. Both old and new fields should have consistent values.

### 6. Remove old fields

Once all read/write paths use the VO, remove the primitive fields:

```python
class Order(Aggregate):
    order_total: Money | None = None  # Only the VO remains
```

### 7. Handle event schema changes

If events carry the old field names, you need an upcaster:

```python
from protean import Aggregate, Event, Upcaster, ValueObject


class OrderPlaced(Event, part_of="Order"):
    __version__ = 2
    order_id: str
    total: Money | None = None  # Was: total_amount + total_currency

class OrderPlacedV1Upcaster(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["total"] = {
            "amount": data.pop("total_amount", 0.0),
            "currency": data.pop("total_currency", "USD"),
        }
        return data
```

## When NOT to extract

- **Unrelated fields that happen to be the same type**: Two `str` fields don't automatically form a VO
- **When it breaks your API contract**: If external consumers depend on flat field names, consider the migration cost

## Related

- [common-value-objects.md](common-value-objects.md): Catalog of common VOs
- [upcaster SKILL.md](../../upcaster/SKILL.md): Event schema migration

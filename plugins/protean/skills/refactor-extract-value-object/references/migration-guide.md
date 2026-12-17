# Migration Guide

How to safely migrate from primitive fields to value objects in a running system.

## Step-by-step

### 1. Add the value object class

Create the VO in a shared location if used across aggregates, or alongside the aggregate if used only once.

```python
from decimal import Decimal as D


class Money(ValueObject):
    amount = Decimal(precision=19, scale=4, required=True)
    currency = String(max_length=3, default="USD")
```

### 2. Add the new VO field alongside old fields

Don't remove the old fields yet. Add the new field in parallel:

```python
from protean.fields import ValueObject as ValueObjectField

class Order(Aggregate):
    # Old fields (keep temporarily)
    total_amount = Decimal(precision=19, scale=4, default=D(0))
    total_currency = String(default="USD")
    # New field
    total = ValueObjectField(Money)
```

### 3. Update write paths

Change all methods that set the primitive fields to also set the VO field:

```python
def place(self, items):
    calculated = sum(i.price * i.qty for i in items)
    self.total_amount = calculated  # Old (keep)
    self.total = Money(amount=calculated)  # New
```

### 4. Update read paths

Change all code that reads primitive fields to read from the VO:

```python
# fragment
# Before
if order.total_amount > MAX_ORDER:
    ...

# After
if order.total.amount > MAX_ORDER:
    ...
```

### 5. Verify with tests

Run the full test suite. Both old and new fields should have consistent values.

### 6. Remove old fields

Once all read/write paths use the VO, remove the primitive fields:

```python
class Order(Aggregate):
    total = ValueObjectField(Money)  # Only the VO remains
```

### 7. Handle event schema changes

If events carry the old field names, you need an upcaster:

```python
from protean import Aggregate, Event, Upcaster, ValueObject

class OrderPlaced(Event, part_of="Order"):
    __version__ = 2
    order_id = Identifier(required=True)
    total = ValueObjectField(Money)  # Was: total_amount + total_currency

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

- **Unrelated fields that happen to be the same type**: Two `String` fields don't automatically form a VO
- **When it breaks your API contract**: If external consumers depend on flat field names, consider the migration cost

## Related

- [common-value-objects.md](common-value-objects.md): Catalog of common VOs
- [upcaster SKILL.md](../../upcaster/SKILL.md): Event schema migration

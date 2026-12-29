# Anti-Patterns in Value Object Extraction

## Over-extraction

Extracting VOs where none are needed:

```python
# fragment
# Bad: VO for a single field with no behavior
class CustomerName(ValueObject):
    value: str = field(max_length=100)
# Just use: name: str on the aggregate
```

```python
# Good: VO when there IS behavior or multiple fields
class PersonName(ValueObject):
    first: str = field(max_length=100)
    last: str = field(max_length=100)

    def full(self) -> str:
        return f"{self.first} {self.last}"
```

## Inconsistent extraction

Extracting in one place but not another:

```python
# fragment
from protean.fields import field


# Inconsistent: Money on aggregate but not on entity
class Order(Aggregate):
    total: Money | None = None  # Extracted

class LineItem(Entity, part_of="Order"):
    # Still primitive!
    unit_price_amount: Decimal | None = field(precision=19, scale=4, default=None)
    unit_price_currency: str | None = field(max_length=3, default=None)
```

Extract the concept on every aggregate and entity that carries it.

## Related

- [migration-guide.md](migration-guide.md): Safe migration steps
- [common-value-objects.md](common-value-objects.md): Reference implementations

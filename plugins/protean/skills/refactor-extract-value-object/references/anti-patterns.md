# Anti-Patterns in Value Object Extraction

## Over-extraction

Extracting VOs where none are needed:

```python
# fragment
# Bad: VO for a single field with no behavior
class CustomerName(ValueObject):
    value = String(required=True)
# Just use: name = String(required=True) on the aggregate
```

```python
# Good: VO when there IS behavior or multiple fields
class PersonName(ValueObject):
    first = String(required=True)
    last = String(required=True)

    def full(self) -> str:
        return f"{self.first} {self.last}"
```

## Inconsistent extraction

Extracting in one place but not another:

```python
# fragment
from protean.fields import ValueObject as ValueObjectField

# Inconsistent: Money on aggregate but not on entity
class Order(Aggregate):
    total = ValueObjectField(Money)  # Extracted

class LineItem(Entity, part_of="Order"):
    unit_price_amount = Decimal(precision=19, scale=4)  # Still primitive!
    unit_price_currency = String()
```

Extract the concept on every aggregate and entity that carries it.

## Related

- [migration-guide.md](migration-guide.md): Safe migration steps
- [common-value-objects.md](common-value-objects.md): Reference implementations

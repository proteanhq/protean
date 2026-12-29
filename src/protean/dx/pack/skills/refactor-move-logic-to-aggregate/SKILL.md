---
name: refactor-move-logic-to-aggregate
description: >
  Move business logic from handlers, services, or endpoints into aggregate methods where it belongs.
  Detects "logic leak" (validation, calculations, state transitions, and business rules scattered
  outside the domain model) and refactors them into rich aggregate methods with proper invariants.
  Use when the user says "move logic to aggregate", "handler is too fat", "fix logic leak",
  "enrich my aggregate", "make aggregate rich", "handler has too much logic", "anemic domain model",
  or when an audit identifies logic leaks or anemic aggregates.
license: Apache-2.0
compatibility: "Requires Python 3.12+, protean framework"
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [aggregate, command-handler, event-handler]
  diagnostic_codes: [AGGREGATE_NO_INVARIANTS]
---

# Refactor: Move Logic to Aggregate

> **Illustrative, guided refactoring.** This is a before→after walkthrough, not an
> automated transform: recognize the smell and apply the change yourself, adapting to the
> code at hand. The `move_logic_*_before/domain.py` asset is the intentional starting point
> (anemic aggregate / fat handler); the `*_after/domain.py` asset shows the rich-aggregate target.

Identify business logic that has leaked out of aggregates into handlers, services, or endpoints,
and move it back into rich aggregate methods with proper invariants and events.

## What this produces

| Output | Purpose |
|--------|---------|
| **Rich aggregate methods** | Business logic encapsulated in the aggregate |
| **Aggregate invariants** | Validation rules as `@invariant.post` decorators |
| **Thin handlers** | Handlers reduced to load → call → persist |
| **Updated tests** | Tests for aggregate behavior, not handler internals |

## Detection patterns

### The "controller handler"

Handler does validation, calculation, construction, and persistence:

```python
# fragment
# RED FLAG: handler has 10+ lines of logic
@handle(PlaceOrder)
def place_order(self, command):
    if not command.items:                    # Validation
        raise ValidationError(...)
    total = sum(i.price * i.qty ...)         # Calculation
    if total > MAX:                          # Business rule
        raise ValidationError(...)
    order = Order(total=total, status="PLACED")  # Construction
    domain.repository_for(Order).add(order)
```

### The "anemic aggregate"

Aggregate is a data bag: no methods, no invariants:

```python
# fragment
from decimal import Decimal


# RED FLAG: only fields, no behavior
class Order(Aggregate):
    customer_id: str = field(max_length=36)
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="DRAFT")
    # No methods!
```

### Specific signals

| Signal | Where found | What to move |
|--------|------------|-------------|
| `if` + `raise ValidationError` | Handler | `@invariant.post` on aggregate |
| Arithmetic / calculations | Handler | Aggregate method |
| `self.status = "..."` | Handler setting aggregate fields | Aggregate state-transition method |
| Multiple attribute assignments | Handler building aggregate state | Aggregate factory or method |
| `if status != "X": raise` | Handler guard clause | Aggregate method pre-condition |

## Process

### Step 1: Identify the logic to move

Read the handler and categorize each line:

| Line | Category | Destination |
|------|----------|-------------|
| `if not command.items: raise` | Validation | Aggregate invariant or method guard |
| `total = sum(...)` | Calculation | Aggregate method |
| `if total > MAX: raise` | Business rule | Aggregate invariant |
| `order.status = "PLACED"` | State transition | Aggregate method |
| `repo.add(order)` | Persistence | Stays in handler |
| `order = Order(...)` | Construction | Stays in handler (or factory) |

### Step 2: Create aggregate methods

The order's methods use a `Money` value object, a `LineItem` entity and an
`OrderPlaced` event. The handler in Step 4 takes a `PlaceOrder` command:

```python
from decimal import Decimal
from typing import Any


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")


class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Money


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    total: Decimal = field(precision=19, scale=4)


class PlaceOrder(Command, part_of="Order"):
    customer_id: str = field(max_length=36)
    items: list[dict[str, Any]] = field(default_factory=list)
```

For each group of logic, create an aggregate method on `Order`: here `place()` and
`_calculate_total()`. Step 3 shows the whole class, with these methods and its
invariants.

### Step 3: Add invariants

Move validation from handlers into `@invariant.post`. With the methods from Step
2, the `Order` class reads:

```python
from decimal import Decimal

from protean import Aggregate
from protean.exceptions import ValidationError


class Order(Aggregate):
    customer_id: str = field(max_length=36)
    items: list[LineItem] = field(default_factory=list)
    total: Money | None = None
    status: str = field(max_length=20, default="DRAFT")

    def place(self, items: list[dict]) -> None:
        """Place the order with the given items."""
        for item_data in items:
            self.items.append(LineItem.from_dict(item_data))
        self.total = self._calculate_total()
        self.status = "PLACED"
        self.raise_(OrderPlaced(order_id=self.id, total=self.total.amount))

    def _calculate_total(self) -> Money:
        """Sum all line item totals."""
        total = Decimal(0)
        for item in self.items:
            total += item.unit_price.amount * item.quantity
        return Money(amount=total)

    @invariant.post
    def must_have_items_when_placed(self):
        """A placed order must have at least one item."""
        if self.status == "PLACED" and not self.items:
            raise ValidationError({"items": ["Placed order must have items"]})

    @invariant.post
    def total_must_not_exceed_maximum(self):
        """Order total cannot exceed $50,000."""
        if self.total and self.total.amount > 50000:
            raise ValidationError({"total": ["Exceeds maximum order amount"]})
```

Do not skip this step. An aggregate that ends the refactor with rich methods but no
`@invariant.pre` or `@invariant.post` is still reported as `AGGREGATE_NO_INVARIANTS`: the
logic moved off the handler, but the consistency boundary enforces nothing. The rules you
deleted from the handler in Step 1 are the invariants to declare here.

### Step 4: Slim down the handler

The handler becomes load → call → persist:

```python
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id)
        # Each item is a plain dict. `place()` builds the `LineItem` from it.
        order.place(items=command.items)
        domain.repository_for(Order).add(order)
```

**The ideal handler is 3-5 lines**: load/create aggregate, call one method, persist.

### Step 5: Move tests to aggregate level

A test that drives the handler checks the rule through its internals:

```python
# fragment
# Before: testing handler internals
def test_place_order_validates_items():
    with pytest.raises(ValidationError):
        handler.place_order(PlaceOrder(items=[]))
```

Test the aggregate's behavior directly instead:

```python
import pytest

from protean.exceptions import ValidationError


# After: testing aggregate behavior
def test_order_must_have_items_when_placed():
    order = Order(customer_id="CUST-001")
    with pytest.raises(ValidationError):
        order.place(items=[])  # Invariant fires
```

Placing an order with one line sets the total from that line:

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    order = Order(customer_id="CUST-001")
    order.place(
        items=[
            {"product_id": "P-1", "quantity": 2, "unit_price": {"amount": "10.00"}}
        ]
    )
    assert order.total.amount == Decimal("20.00")
```

## Common mistakes

1. **Moving persistence into the aggregate**: `repository.add()` stays in the handler.
   Aggregates don't know about persistence.

2. **Creating a method per field**: If the handler sets 3 fields, create ONE method
   that captures the business operation, not 3 setter methods.

3. **Leaving events in the handler**: `raise_()` belongs inside the aggregate method,
   not in the handler after calling the method.

4. **Over-guarding**: Not every `if` is an invariant. Simple null checks in handlers
   (`if not command.customer_id`) are often handled by a field with no default, which is required.

## Examples

- Ticket: [before](assets/move_logic_ticket_before/domain.py) and [after](assets/move_logic_ticket_after/domain.py)

## Detailed references

- [Identifying logic leaks](references/identifying-logic-leaks.md): Heuristics and examples
- [Anti-patterns](references/anti-patterns.md): Common refactoring mistakes

## Related skills

- [aggregate](../aggregate/SKILL.md): Aggregate patterns
- [command-handler](../command-handler/SKILL.md): Handler patterns
- [audit-domain](../audit-domain/SKILL.md): Detects logic leaks

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports

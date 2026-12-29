# Invariants and Business Rules

Invariants are business rules that must always hold true for an aggregate. Protean provides decorators to enforce invariants before and after state changes.

## Code

The complete implementation is in [assets/aggregate_with_invariants/domain.py](../assets/aggregate_with_invariants/domain.py).

## Types of Invariants

### Pre-Condition Invariants (`@invariant.pre`)

Pre-conditions are checked **before** a state change. A failing pre-condition
rejects the change, so the field keeps its old value:

```python
from decimal import Decimal

from protean import Aggregate, Entity
from protean.exceptions import ValidationError


class Account(Aggregate):
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="active")

    @invariant.pre
    def account_must_be_active(self):
        if self.status != "active":
            raise ValidationError(
                {"status": [f"Cannot perform transactions on {self.status} account"]}
            )

    def withdraw(self, amount):
        # Pre-invariant checked first, on the assignment
        self.balance -= amount
```

### Post-Condition Invariants (`@invariant.post`)

Post-conditions are checked **after** a state change. The `amount <= 0` check
validates a method argument, so it stays in the method. The balance limit is a
rule on the aggregate's state, so it is an invariant:

```python
from decimal import Decimal


class Account(Aggregate):
    account_number: str = field(identifier=True, max_length=50)
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    overdraft_limit: Decimal = field(precision=19, scale=4, default=Decimal(0))

    @invariant.post
    def balance_must_be_above_overdraft_limit(self):
        if self.balance < -self.overdraft_limit:
            raise ValidationError(
                {
                    "_entity": [
                        f"Balance {self.balance} cannot be below "
                        f"overdraft limit -{self.overdraft_limit}"
                    ]
                }
            )

    def withdraw(self, amount):
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        self.balance -= amount
        # Post-invariant checked here, on the assignment
```

## Walkthrough

### Raising the Error

An invariant signals a broken rule by raising `ValidationError` with a dict that
maps a key to a list of messages:

```python
# fragment
raise ValidationError({"_entity": ["Balance cannot be below overdraft limit"]})
```

- A rule about one field uses that field's name as the key, even when another
  field decides whether the rule applies ("a placed order must have line items"
  uses `line_items`). A rule that compares fields, such as a balance against an
  overdraft limit, uses `_entity`, the key the framework itself uses.
- Protean catches only `ValidationError` from an invariant. It collects the
  messages from every failing invariant and raises one `ValidationError`. On an
  aggregate or entity, `err.codes` holds `INVARIANT_PRE_FAILED` or
  `INVARIANT_POST_FAILED`. On a value object it holds
  `VALUE_OBJECT_INVARIANT_FAILED`. A `code=` argument on the decorator replaces
  the default code.
- Any other exception (`ValueError`, a custom exception class) gets no code.
  Raised while the object is being built, it comes back as
  `ValidationError({"_entity": [...]})`. Raised on a later change, it escapes
  as it is. A plain-string `ValidationError("...")` fails with a `TypeError`,
  because the framework reads the messages as a dict.

### Multiple Invariants

```python
class Warehouse(Aggregate):
    current_stock: float = 0.0
    reserved_stock: float = 0.0
    max_capacity: float

    @invariant.post
    def stock_cannot_be_negative(self):
        if self.current_stock < 0:
            raise ValidationError({"current_stock": ["Stock cannot be negative"]})

    @invariant.post
    def reserved_cannot_exceed_current(self):
        if self.reserved_stock > self.current_stock:
            raise ValidationError(
                {"_entity": ["Reserved stock cannot exceed current stock"]}
            )

    @invariant.post
    def total_cannot_exceed_capacity(self):
        if self.current_stock > self.max_capacity:
            raise ValidationError({"_entity": ["Stock exceeds capacity"]})
```

All post-invariants are checked on every field assignment. If any fails, the
assignment raises `ValidationError` and is undone: the field keeps its previous
value and the aggregate's changed flag goes back to what it was before the
change. This holds for every kind of
field, for a change to a child list such as `self.items.append(item)` or
`self.items.remove(item)`, for every change in
an `atomic_change` block whose end check fails, and for the field changes an
`@apply` handler made when a check after it fails in `raise_()` on an
event-sourced aggregate.

### Combining Pre and Post Invariants

```python
class OrderLine(Entity, part_of="Order"):
    sku: str = field(max_length=50)
    quantity: int = field(min_value=1, default=1)


class Order(Aggregate):
    status: str = field(max_length=20, default="draft")
    line_items: list["OrderLine"] = field(default_factory=list)

    @invariant.pre
    def order_must_be_draft_to_modify(self):
        if self.status != "draft":
            raise ValidationError({"status": ["Cannot modify non-draft order"]})

    @invariant.post
    def placed_order_must_have_items(self):
        if self.status == "placed" and not self.line_items:
            raise ValidationError({"line_items": ["Cannot place order without items"]})

    def add_item(self, item: OrderLine):
        # Adding a child checks the root's invariants too
        # Pre-check: must be draft
        self.line_items.append(item)
        # Post-check: runs, but won't fail (still draft)

    def place_order(self):
        # Pre-check: must be draft
        self.status = "placed"
        # Post-check: must have items
```

## Common Patterns

### Soft Invariants (Warnings)

To log a violation without failing, return without raising:

```python
import logging

@invariant.post
def warn_on_low_stock(self):
    if self.current_stock < self.reorder_level:
        logging.warning(
            f"Stock for {self.name} is below reorder level"
        )
    # Don't raise - this is a warning, not a hard failure
```

## Testing Invariants

```python
from decimal import Decimal

import pytest


def test_account_overdraft_invariant():
    account = Account(
        account_number="ACC-1", balance="1000.00", overdraft_limit="100.00"
    )

    # Should succeed
    account.withdraw(Decimal("1000.00"))
    assert account.balance == Decimal("0")

    # Should fail
    with pytest.raises(ValidationError) as exc:
        account.withdraw(Decimal("200.00"))
    assert "INVARIANT_POST_FAILED" in exc.value.codes
    assert "_entity" in exc.value.messages
```

## When Invariants Are Checked

Protean checks invariants at these points:

1. **At the end of `__init__`**: post-invariants run once the new instance is
   built. Pre-invariants do not run here.
2. **On every field assignment**: pre-invariants run before the new value is
   set, and post-invariants run after it. A method that changes state is checked
   at each assignment it makes. A change to a child entity (adding, removing, or
   setting a field on it) checks the invariants on the aggregate root as well. A child entity's own
   invariants start when the entity joins the aggregate.
3. **At the end of an `atomic_change` block**: `with atomic_change(account):`
   (`from protean import atomic_change`) runs the pre-invariants once at the
   start and defers the post-invariants to the end of the block. Use it when
   several fields must change together and are invalid in between.

`repository.add()` does not check invariants again. A broken rule raises at the
assignment that breaks it, before the aggregate reaches the repository.

```python
from decimal import Decimal

from protean import atomic_change

domain.init()

with domain.domain_context():
    # Checked at the end of __init__
    try:
        Account(account_number="ACC-1", balance="-500.00", overdraft_limit="100.00")
    except ValidationError as exc:
        print(exc.messages)  # {'_entity': [...]}

    # Checked on the assignment inside withdraw()
    account = Account(
        account_number="ACC-2", balance="1000.00", overdraft_limit="100.00"
    )
    try:
        account.withdraw(Decimal("1200.00"))
    except ValidationError as exc:
        print(exc.messages)

    # Checked on a direct field change
    account = Account(
        account_number="ACC-3", balance="500.00", overdraft_limit="100.00"
    )
    try:
        # Raises here, not when the account is persisted
        account.balance = Decimal("-200.00")
    except ValidationError as exc:
        print(exc.messages)

    # Deferred to the end of the block
    account = Account(
        account_number="ACC-4", balance="500.00", overdraft_limit="100.00"
    )
    with atomic_change(account):
        account.balance = Decimal("-800.00")  # Invalid for now, not checked yet
        account.overdraft_limit = Decimal("1000.00")  # Valid again when the block ends
```

## Related

- [Anti-patterns](./anti-patterns.md): Common invariant mistakes
- [domain-service](../../domain-service/SKILL.md): Cross-aggregate invariants

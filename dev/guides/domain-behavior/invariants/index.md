# Invariants

DDD CQRS ES

[Field-level validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md) catch type errors, missing values, and range violations, but they cannot express rules that span multiple fields or depend on the aggregate's overall state. For example, no single field constraint can enforce business rules such as "an order's total must equal the sum of its items" or "a shipment can only be dispatched if the order is confirmed".

Invariants fill this gap. They are business rules or constraints that must **always** be true within a domain concept. Protean treats invariants as explicit and visible in the model, with the `@invariant` decorator. You can define invariants on Aggregates, Entities, Value Objects, and [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md).

Commands, events, queries and projections take no invariants

A command, event, query or projection with an `@invariant` method raises `IncorrectUsageError` when Python creates the class. The check covers methods inherited from a base class too. Put a rule on a command's or event's data in field constraints and `validators=[...]`.

For background on why invariants are fundamental to DDD and how they keep your domain always valid, see [Invariants concept](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md).

## `@invariant` decorator

Invariants are defined using the `@invariant` decorator with either a `.pre` or `.post` qualifier. You must always use `@invariant.pre` or `@invariant.post`, plain `@invariant` without a qualifier is not valid.

```
from datetime import date, timedelta
from enum import Enum

from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class OrderStatus(Enum):
    PENDING = "PENDING"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class Order(Aggregate):
    customer_id: str | None = None
    order_date: date | None = None
    total_amount: float | None = None
    status: OrderStatus | None = None
    items: list["OrderItem"] = field(default_factory=list)

    @invariant.post
    def total_amount_of_order_must_equal_sum_of_subtotal_of_all_items(self):
        if self.total_amount != sum(item.subtotal for item in self.items):
            raise ValidationError({"_entity": ["Total should be sum of item prices"]})

    @invariant.post
    def order_date_must_be_within_the_last_30_days_if_status_is_pending(self):
        if (
            self.status == OrderStatus.PENDING
            and not date.today() - timedelta(days=30) <= self.order_date <= date.today()
        ):
            raise ValidationError(
                {
                    "_entity": [
                        "Order date must be within the last 30 days if status is PENDING"
                    ]
                }
            )

    @invariant.post
    def customer_id_must_be_non_null_and_the_order_must_contain_at_least_one_item(self):
        if not self.customer_id or not self.items:
            raise ValidationError(
                {
                    "_entity": [
                        "Customer ID must be non-null and the order must contain at least one item"
                    ]
                }
            )


class OrderItem(Entity, part_of=Order):
    product_id: str | None = None
    quantity: int | None = None
    price: float | None = None
    subtotal: float | None = None

    @invariant.post
    def the_quantity_must_be_a_positive_integer_and_the_subtotal_must_be_correctly_calculated(
        self,
    ):
        if self.quantity <= 0 or self.subtotal != self.quantity * self.price:
            raise ValidationError(
                {
                    "_entity": [
                        "Quantity must be a positive integer and the subtotal must be correctly calculated"
                    ]
                }
            )
```

In the above example, the `Order` aggregate has three invariants (business conditions). The total amount of the order must always equal the sum of individual item subtotals. The order date must be within the last 30 days if the status is `PENDING`. The order must have a customer and at least one item. The `OrderItem` entity has an invariant of its own.

All methods marked `@invariant` are associated with the domain element when the element is registered with the domain.

Invariant methods **must** raise `ValidationError` (from `protean.exceptions`) when the rule is violated. This is the exception type the framework catches and aggregates. If an invariant raises a different exception type, it will propagate directly to the caller instead of being collected with other invariant violations.

## `pre` and `post` Invariants

The `@invariant` decorator has two flavors, **`pre`** and **`post`**.

**`post` invariants** are triggered after elements are constructed or updated. They ensure that the aggregate is in a valid state after the change. An entity runs its `pre` and `post` invariants once an aggregate holds it. See [Entities Built on Their Own](#entities-built-on-their-own).

**`pre` invariants** are triggered before elements are updated. They are used to check whether a proposed change is allowed given the current state.

### Pre-invariant example

Pre-invariants are useful when you want to guard against invalid transitions. For example, checking that an account has sufficient balance before a withdrawal:

```
from protean import Aggregate, Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Account(Aggregate):
    account_number: str = field(max_length=50, unique=True)
    balance: float = 0.0
    status: str = field(choices=["ACTIVE", "FROZEN"], default="ACTIVE")

    @invariant.pre
    def account_must_be_active_to_transact(self):
        if self.status == "FROZEN":
            raise ValidationError({"_entity": ["Cannot modify a frozen account"]})

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance < 0:
            raise ValidationError({"_entity": ["Insufficient funds"]})

    def withdraw(self, amount: float):
        self.balance -= amount
```

When `withdraw()` is called, the flow is:

1. **Pre-invariants** fire, `account_must_be_active_to_transact` checks the current state. If the account is frozen, `ValidationError` is raised and the assignment `self.balance -= amount` never happens.
1. The attribute assignment `self.balance -= amount` executes.
1. **Post-invariants** fire, `balance_must_not_be_negative` checks the resulting state. If the balance went negative, `ValidationError` is raised and the assignment is rolled back: `balance` keeps its previous value and the account's changed flag goes back to what it was before the assignment.

If a method changes two fields and the second change breaks a post-invariant, the first change stays.

A `pre` invariant can itself change the aggregate. When the assignment or the list call that ran it then fails, Protean undoes those changes too. It also undoes what a `post` invariant changed during a failed list call or a failed assignment to a child list field or a single child field. These changes include a field the invariant deleted with `del`. Protean also discards the events raised on the aggregate during the failed write. The events stay when a `post` invariant saved the aggregate in that write and the save was not rolled back before the write failed. Two kinds of change stay:

- A change that the invariant made to another aggregate.
- A change that the invariant made when an `atomic_change` block started. Protean runs the `pre` invariants before the block takes its copy of the aggregate.

Rollback applies to every kind of field, on the aggregate and on its child entities: plain fields, value object fields with their embedded attributes, a child entity's parent object with its `<parent>_id` attribute, and child entity fields. A failed list call on a `list[Child]` field, such as `order.items.append(item)`, is undone the same way. A failed `remove` also restores the child's own children. The assignment is also undone when an invariant fails with an error other than `ValidationError`, such as a `TypeError` from comparing `None`.

A change made to a list, dict or set field in place, such as `self.tags.append("x")`, `self.tags += ["x"]` or `self.labels.add("x")`, counts as an assignment of the changed value. When a check fails, the call raises `ValidationError` and the field keeps its value from before the call. Inside an `atomic_change` block, in-place changes are undone as well, because the block keeps a copy of every field from block entry.

An `atomic_change` block is rolled back as a whole: when the check at its end fails, the aggregate and its child entities go back to their state from block entry, including association changes (see below). Events raised inside the block are discarded too. An exception raised by the code inside the block does not roll it back. On an event-sourced aggregate, `raise_()` runs the `@apply` handler inside `atomic_change`. So when a check fails after the handler runs, `raise_()` undoes the handler's field changes and also discards the event.

Note

`pre` invariants are not applicable when aggregates and entities are being initialized. Their validations only kick in when an element is being changed or updated from an existing state.

Note

`pre` invariant checks are not applicable to `ValueObject` elements because they are immutable. They cannot be changed once initialized.

## When Invariants Run

Invariant validations are triggered throughout the lifecycle of domain objects. The aggregate is the root of the triggering mechanism. Protean runs validations recursively: first on the aggregate, then on each enclosed entity.

### Post-Initialization

Immediately after an aggregate is initialized, Protean runs its **post-invariant** checks and those of its entities. The aggregate therefore starts in a valid state.

```
In [1]: from datetime import date

In [2]: Order(
   ...:    customer_id="1",
   ...:    order_date=date.today(),
   ...:    total_amount=100.0,
   ...:    status="PENDING",
   ...:    items=[
   ...:        OrderItem(product_id="1", quantity=2, price=10.0, subtotal=20.0),
   ...:        OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
   ...:    ],
   ...:)
...
ValidationError: {'_entity': ['Total should be sum of item prices']}
```

### Entities Built on Their Own

You can build an `OrderItem` before any `Order` holds it. Until then, Protean runs the item's field checks and the transition checks of its `Enum` fields. Its `pre` and `post` invariants wait, because they can read the parent through `self.order`.

The `post` invariants first run when the item joins the order. The item joins through the `Order` constructor, a list call such as `order.items.append(item)` or an assignment. The `pre` invariants first run before the next change to the order. This example adds an item that fails a `post` invariant:

```
class Order(Aggregate):
    max_quantity: int = 10
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int = 1

    @invariant.post
    def quantity_must_fit_the_order(self):
        if self.quantity > self.order.max_quantity:
            raise ValidationError({"quantity": ["Over the order's maximum"]})


def add_large_item(order):
    item = OrderItem(product_name="Widget", quantity=50)  # Runs the field checks
    order.items.append(item)  # Runs the invariant, which raises
```

The error comes from the `Order`, so its `location` is `"Order"`. The message keeps the key that the invariant raised, `quantity`. The refused item stays out of `order.items`.

An item refused on its first join still waits, and it can join another order.

When the `Order` constructor raises an error, Protean restores each child you passed to it as a field value. An item that another order holds stays with that order and keeps its field values. Protean also restores the children passed to the constructor of an entity.

Your own constructor code can also change the other order. A change to a field of that order stays, and so does an item added to it or removed from it.

An entity held by another entity waits too. Its `post` invariants first run when the outermost entity joins the aggregate.

### Attribute Changes

Every attribute change in an aggregate or its enclosed entities triggers invariant validation throughout the aggregate cluster. As a result, any modification keeps the domain model consistent.

```
In [1]: from datetime import date

In [2]: order = Order(
   ...:     customer_id="1",
   ...:     order_date=date.today(),
   ...:     total_amount=100.0,
   ...:     status="PENDING",
   ...:     items=[
   ...:         OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
   ...:         OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
   ...:     ],
   ...: )
   ...:

In [3]: order.total_amount = 140.0
...
ValidationError: {'_entity': ['Total should be sum of item prices']}
```

Validation runs on every assignment because `__setattr__` intercepts every field assignment and runs the full pre-check → validate → post-check cycle. See [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#how-it-works) for the complete mechanism.

### Entity-to-Root Delegation

When a child entity in an aggregate changes an attribute, invariants fire on the **root aggregate**, not just the entity itself. This ensures that cross-entity business rules (defined on the aggregate) are always enforced, even when the mutation happens deep in the aggregate cluster.

### Adding and Removing Entities

List calls that add or remove a child of a `list[Child]` field, such as `order.items.append(item)`, also trigger invariants. So does an assignment of a new list. Both pre-invariants and post-invariants fire, just as they do for direct attribute assignments.

```
In [4]: order.items.append(OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0))
...
ValidationError: {'_entity': ['Total should be sum of item prices']}
```

Adding an item changes the sum of item subtotals. The new sum no longer matches `total_amount`, so the post-invariant fires immediately.

When adding or removing entities requires coordinated changes (like updating a total), use `atomic_change` to batch the mutations.

## Atomic Changes

Sometimes you need to change multiple attributes together. In that case, validations should not trigger until the entire operation is complete. The `atomic_change` context manager can be used to achieve this.

Within the `atomic_change` context manager, the cycle works as follows:

1. **Pre-invariants fire on entry**: The current state is validated.
1. **Invariant checks are suspended** during the block. Individual assignments do not trigger pre/post checks.
1. **Post-invariants fire on exit**: The final state is validated. If a check fails, `ValidationError` is raised and every change made inside the block is undone.

```
from protean import atomic_change


def add_third_item(order):
    with atomic_change(order):
        order.total_amount = 120.0
        order.items.append(
            OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0)
        )
```

Called on the order from the earlier examples, `add_third_item()` changes the total and adds the item, and the check at the end of the block passes:

```
In [1]: from datetime import date

In [2]: order = Order(
   ...:     customer_id="1",
   ...:     order_date=date.today(),
   ...:     total_amount=100.0,
   ...:     status="PENDING",
   ...:     items=[
   ...:         OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
   ...:         OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
   ...:     ],
   ...: )

In [3]: add_third_item(order)

In [4]: order.total_amount, len(order.items)
Out[4]: (120.0, 3)
```

If you make the same two updates one after another, outside `atomic_change`, the first update fails. On a fresh order with the same two items, setting the total alone breaks the post-invariant:

```
In [5]: order = Order(
   ...:     customer_id="1",
   ...:     order_date=date.today(),
   ...:     total_amount=100.0,
   ...:     status="PENDING",
   ...:     items=[
   ...:         OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
   ...:         OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
   ...:     ],
   ...: )

In [6]: order.total_amount = 120.0
...
ValidationError: {'_entity': ['Total should be sum of item prices']}
```

Save the aggregate after the block exits. Inside the block, `repository.add()` raises `IncorrectUsageError` and stores no row, because the block has not yet checked the final state.

`atomic_change` is also used internally by `raise_()` in event-sourced aggregates to wrap `@apply` handlers, see [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#es-raise-apply) for details.

Note

`atomic_change` can only be applied when updating or changing an already initialized element.

## Invariant Inheritance

A subclass inherits every `@invariant.pre` and `@invariant.post` method of its parents, and can add its own. This holds for aggregates, entities, value objects and domain services.

To replace an inherited invariant, define an `@invariant.pre` or `@invariant.post` method of the same name in the subclass. The subclass method runs in place of the parent method, under its own stage.

```
# fragment
from protean import Aggregate


class Order(Aggregate):
    total: float | None = None

    @invariant.post
    def total_within_limit(self):
        if self.total is not None and self.total > 1000:
            raise ValidationError({"total": ["Total must be at most 1000"]})


class WholesaleOrder(Order):
    @invariant.post
    def total_within_limit(self):
        if self.total is not None and self.total > 50000:
            raise ValidationError({"total": ["Total must be at most 50000"]})
```

`WholesaleOrder(total=5000)` passes, and `Order(total=5000)` fails.

A `pre` method can replace a `post` invariant, and the parent's `post` check then stops running. Protean runs no `pre` invariant when it creates an aggregate, so the rule no longer applies there. Adding an entity to an aggregate runs the `pre` invariants of the aggregate and of the entities it already holds. It skips the `pre` methods of the entity that joins. A value object runs only `post` invariants, so a `pre` method in a value object subclass removes the inherited rule.

A plain method, with no `@invariant` marker, cannot replace an inherited invariant. When a subclass defines one with the name of an inherited invariant, Protean raises `IncorrectUsageError` as it registers the class. An entity or value object class that is never registered raises when it is first instantiated.

```
IncorrectUsageError: `WholesaleOrder.total_within_limit` shadows the invariant `total_within_limit` of `Order` with a plain method. Mark `total_within_limit` with `@invariant.pre` or `@invariant.post` to replace the inherited invariant.
```

An invariant must be an instance method. An `@invariant` method wrapped in `@classmethod` or `@staticmethod` raises `IncorrectUsageError` in the same way.

## Error Structure

When invariants raise `ValidationError`, the framework aggregates all violations into a single `ValidationError` with a dictionary structure:

```
ValidationError({
    '_entity': ['Total should be sum of item prices'],
    'balance': ['Insufficient funds'],
})
```

The `_entity` key is a convention for errors that apply to the entity as a whole rather than a specific field. Multiple invariant violations are collected and reported together.

### Coded diagnostics

The raised `ValidationError` also carries a stable **code** you can act on without reading the messages. On an aggregate, entity, or domain service, a failed `@invariant.post` carries `INVARIANT_POST_FAILED` and a failed `@invariant.pre` carries `INVARIANT_PRE_FAILED`; a failed value object invariant carries `VALUE_OBJECT_INVARIANT_FAILED`. The exception's `rationale` and `fix` resolve from that code.

```
def change_total(order):
    try:
        order.total_amount = 140.0
    except ValidationError as exc:
        print(exc.code)  # "INVARIANT_POST_FAILED"
        print(exc.codes)  # ["INVARIANT_POST_FAILED"]
        print(exc.fix)  # how to fix it, from the registry
```

When several invariants fail together, `exc.codes` lists each distinct code once. Two failed `@invariant.post` checks give `["INVARIANT_POST_FAILED"]`, so `exc.code` is still `"INVARIANT_POST_FAILED"`. When the failures carry different codes, `exc.code` is `None` because no single one names the failure. The errors dict lists every message either way.

Pass `code` to stamp a specific code on an invariant:

```
# fragment
@invariant.post(code="ORDER_TOTAL_MISMATCH")
def total_matches_items(self):
    if self.total_amount != sum(item.subtotal for item in self.items):
        raise ValidationError({"_entity": ["Total should be sum of item prices"]})
```

The failure then carries `"ORDER_TOTAL_MISMATCH"` in `code` and `codes`. A code you define yourself is carried as given; `rationale` and `fix` resolve only for codes in Protean's registry. See the [init-time and runtime diagnostics reference](https://docs.proteanhq.com/dev/reference/init-diagnostics/#invariants) for the built-in codes.

______________________________________________________________________

See also

**Background:** [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): The complete story of how Protean's four validation layers work together to guarantee your domain objects are never invalid.

**Concept overview:** [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): Why invariants are fundamental to DDD and how they keep your domain always valid.

**Related guides:**

- [Validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md): Field-level constraints (Layer 1).
- [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md): Enforcing state machine rules with an `Enum` field.
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): Changing state through methods on the aggregate.
- [How assignments are checked](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#how-it-works): The `__setattr__` mechanism that triggers invariants.
- [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md): Cross-aggregate invariants in domain services.

**Patterns:** [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Choosing the right layer for each kind of validation rule.

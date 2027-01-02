# Invariants

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to check a business rule with an invariant on an aggregate, entity or
value object. To learn what an invariant is and when Protean runs it, see
[Invariants](../../concepts/foundations/invariants.md).

## Declare an invariant

Decorate a method with `@invariant.post` to check the state after the aggregate is
built and after each change, except
[two kinds of write](../../concepts/foundations/invariants.md#writes-that-run-no-invariant).
Raise `ValidationError` when the rule does not hold:

```python hl_lines="24-25 29-30 43-44"
--8<-- "guides/domain-behavior/001/domain.py:full"
```

Use the field name as the key of the error. When the rule covers several fields,
use `_entity` as the key.

An `Order` whose total does not match its items is refused:

```shell hl_lines="14"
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

Always write `.post` or `.pre`. Plain `@invariant` is not valid.

Raise only `ValidationError`. Protean collects the messages of every failed
invariant into one `ValidationError`. Any other exception goes to the caller at
once, and the remaining invariants do not run.

Put a rule on a single field in a [field constraint](validations.md). Put a rule
on the data of a command or an event there too, because
[those elements take no invariants](../../reference/domain-elements/element-bases.md#errors-at-class-creation).

## Guard a change with a `pre` invariant

Decorate a method with `@invariant.pre` to check the current state before a change.
Here, a frozen account refuses every change:

```python
--8<-- "guides/domain-behavior/invariants/001/domain.py:account"
```

On a frozen account, `withdraw()` raises `ValidationError` before the balance
changes. On an active account, a withdrawal above the balance fails the `post`
invariant, and the balance goes back to its previous value.

## Build an entity before its aggregate {#entities-built-on-their-own}

You can build an entity first and add it to the aggregate later. Protean runs none of
its invariants until it joins, so an invariant can read the parent. Here,
`self.cart` is the parent:

```python
--8<-- "guides/domain-behavior/invariants/002/domain.py:attach"
```

The item stays out of `cart.items`, and you can add it to another cart. The
error's `location` is `"Cart"`, and its message keeps the key `quantity`.

## Change several fields together {#atomic-changes}

Wrap changes that are valid only together in an `atomic_change` block. Protean runs
the `pre` invariants when the block starts, and a failure raises before any change.
It runs the `post` invariants at the end of the block:

```python
--8<-- "guides/domain-behavior/001/domain.py:atomic_change"
```

`add_third_item()` changes the total and adds the item:

```shell hl_lines="16"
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

Without the block, the assignment `order.total_amount = 120.0` raises
`ValidationError`, because the third item is not in the order yet.

On an event-sourced aggregate, each `raise_()` call inside the block runs the `post`
invariants too. Put changes that are valid only together in one event.

Save the aggregate after the block. Inside the block, `repository.add()` raises
`IncorrectUsageError` and stores nothing. It raises the same error inside a `post`
invariant that runs when the block ends. The
[`atomic_change` reference](../../reference/api/aggregate.md#atomic_change) says
what the block undoes when a check fails.

## Change the aggregate inside an invariant {#refused-assignments}

An invariant can change its own aggregate, unless the aggregate is event-sourced.
When a check then refuses the field assignment, the field goes back to its previous
value. Protean also undoes what the `pre` and `post` invariants changed for that
assignment in the aggregate and its child entities. Two kinds of change can stay:

- A change to another aggregate.
- An in-place change that a `post` invariant made to another list, dict or set field
  of the assigned entity, such as `self.tags.append("late")`. It stays when the
  refused assignment was to a field that holds no child entities and no `pre`
  invariant changed the same entity for that assignment. Assign a new list
  instead, and Protean undoes the change: `self.tags = [*self.tags, "late"]`.

Save the aggregate after the assignment. Inside an invariant that the assignment runs,
`repository.add()` raises `IncorrectUsageError` and stores nothing. The
[save rule](../../reference/guarantees.md#no-save-inside-an-open-change) lists the
other calls that raise.

## Replace an inherited invariant

A subclass of an aggregate, entity, value object or domain service inherits the
invariants of its parents. To replace one, define an invariant with the same name in
the subclass:

```python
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

Keep the stage of the invariant you replace. When a `pre` method replaces a `post`
invariant, the rule no longer runs at construction. On a value object, the rule
then never runs.

## Act on a failed invariant

Read the code of the `ValidationError` to tell one failure from another without
parsing its messages:

```python
--8<-- "guides/domain-behavior/001/domain.py:codes"
```

Pass `code` to give an invariant a code of its own:

```python
# fragment
@invariant.post(code="ORDER_TOTAL_MISMATCH")
def total_matches_items(self):
    if self.total_amount != sum(item.subtotal for item in self.items):
        raise ValidationError({"_entity": ["Total should be sum of item prices"]})
```

The failure then carries `"ORDER_TOTAL_MISMATCH"` in `code` and `codes`. The
[diagnostics reference](../../reference/init-diagnostics.md#invariants) lists the
built-in codes, and says what `code` holds when several invariants fail together.

---

!!! seealso "See also"
    **Background:** [The Always-Valid Domain](../../concepts/philosophy/always-valid.md): The complete story of how Protean's four validation layers work together to guarantee your domain objects are never invalid.

    **Concept overview:** [Invariants](../../concepts/foundations/invariants.md): Why invariants are fundamental to DDD and how they keep your domain always valid.

    **Related guides:**

    - [Validations](validations.md): Field-level constraints (Layer 1).
    - [Status Transitions](status-transitions.md): Enforcing state machine rules with an `Enum` field.
    - [Aggregate Mutation](aggregate-mutation.md): Changing state through methods on the aggregate.
    - [How assignments are checked](../../concepts/philosophy/always-valid.md#how-it-works): The `__setattr__` mechanism that triggers invariants.
    - [Domain Services](domain-services.md): Cross-aggregate invariants in domain services.

    **Patterns:** [Validation Layering](../../patterns/validation-layering.md): Choosing the right layer for each kind of validation rule.

# Invariants

DDD CQRS ES

Here is how to check a business rule with an invariant on an aggregate, entity or value object. To learn what an invariant is and when Protean runs it, see [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md).

## Declare an invariant

Decorate a method with `@invariant.post` to check the state after the aggregate is built and after each change, except [two kinds of write](https://docs.proteanhq.com/dev/concepts/foundations/invariants/#writes-that-run-no-invariant). Raise `ValidationError` when the rule does not hold:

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

Use the field name as the key of the error. When the rule covers several fields, use `_entity` as the key.

An `Order` whose total does not match its items is refused:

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

To change a link to another aggregate, assign the `Reference` field. An assignment to its identifier field, such as `invoice.customer_id`, runs no invariant.

Always write `.post` or `.pre`. Plain `@invariant` is not valid.

Raise only `ValidationError`. Protean collects the messages of every failed invariant into one `ValidationError`. Any other exception goes to the caller at once, and the remaining invariants do not run.

Put a rule on a single field in a [field constraint](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md). Put a rule on the data of a command or an event there too, because [those elements take no invariants](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation).

## Guard a change with a `pre` invariant

Decorate a method with `@invariant.pre` to check the current state before a change. Here, a frozen account refuses every change:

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

On a frozen account, `withdraw()` raises `ValidationError` before the balance changes. On an active account, a withdrawal above the balance fails the `post` invariant, and the balance goes back to its previous value.

## Build an entity before its aggregate

You can build an entity first and add it to the aggregate later. Protean runs none of its invariants until it joins, so an invariant can read the parent. Here, `self.order` is the parent:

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

The item stays out of `order.items`, and you can add it to another order. The error's `location` is `"Order"`, and its message keeps the key `quantity`.

## Change several fields together

Wrap changes that are valid only together in an `atomic_change` block. Protean runs the `pre` invariants when the block starts, and a failure raises before any change. It runs the `post` invariants at the end of the block:

```
from protean import atomic_change


def add_third_item(order):
    with atomic_change(order):
        order.total_amount = 120.0
        order.items.append(
            OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0)
        )
```

`add_third_item()` changes the total and adds the item:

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

Without the block, the assignment `order.total_amount = 120.0` raises `ValidationError`, because the third item is not in the order yet.

On an event-sourced aggregate, each `raise_()` call inside the block runs the `post` invariants too. Put changes that are valid only together in one event.

Save the aggregate after the block. Inside it, `repository.add()` raises `IncorrectUsageError` and stores nothing. The [`atomic_change` reference](https://docs.proteanhq.com/dev/reference/api/aggregate/#atomic_change) says what the block undoes when a check fails.

## Replace an inherited invariant

A subclass of an aggregate, entity, value object or domain service inherits the invariants of its parents. To replace one, define an invariant with the same name in the subclass:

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

Keep the stage of the invariant you replace. When a `pre` method replaces a `post` invariant, the rule no longer runs at construction. On a value object, the rule then never runs.

## Act on a failed invariant

Read the code of the `ValidationError` to tell one failure from another without parsing its messages:

```
def change_total(order):
    try:
        order.total_amount = 140.0
    except ValidationError as exc:
        print(exc.code)  # "INVARIANT_POST_FAILED"
        print(exc.codes)  # ["INVARIANT_POST_FAILED"]
        print(exc.fix)  # how to fix it, from the registry
```

Pass `code` to give an invariant a code of its own:

```
# fragment
@invariant.post(code="ORDER_TOTAL_MISMATCH")
def total_matches_items(self):
    if self.total_amount != sum(item.subtotal for item in self.items):
        raise ValidationError({"_entity": ["Total should be sum of item prices"]})
```

The failure then carries `"ORDER_TOTAL_MISMATCH"` in `code` and `codes`. The [diagnostics reference](https://docs.proteanhq.com/dev/reference/init-diagnostics/#invariants) lists the built-in codes, and says what `code` holds when several invariants fail together.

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

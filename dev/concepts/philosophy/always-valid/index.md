# The Always-Valid Domain

What if your domain objects could never be invalid?

Most frameworks treat validation as something you do *to* an object: you call `validate()`, check `is_valid()`, and hope someone remembered to run it before saving. Between those explicit checks, the object can exist in any state: missing fields, broken business rules, impossible combinations. The longer it stays invalid, the further the corruption spreads.

Protean takes a different approach. **Domain objects are always valid, or they don't exist.** Every field assignment, every method call, every state transition is automatically checked against constraints and business rules. If a change would violate any rule, it's rejected immediately. The object stays in its previous valid state, and a `ValidationError` tells you exactly what went wrong.

This isn't opt-in. It's the default. You don't write validation middleware, call `clean()` methods, or wire up check pipelines. You declare rules, and Protean enforces them continuously.

______________________________________________________________________

## Four layers of protection

Protean organizes validation into four distinct layers, each catching a different category of error at a different point in the processing pipeline.

```
Layer 1: Field Constraints        →  Type safety, format, range
    ↓
Layer 2: Value Object Invariants  →  Domain concept rules
    ↓
Layer 3: Aggregate Invariants     →  Business rules, cross-field consistency
    ↓
Layer 4: Handler/Service Guards   →  Contextual rules, authorization
```

Each layer relies on the layers before it and adds the checks they don't cover. Together, they form a defense-in-depth strategy where invalid state is caught at the earliest possible moment.

Let's build up an Order domain step by step to see each layer in action.

______________________________________________________________________

## Layer 1: Field constraints

The simplest layer. Declare types, ranges, required-ness, and allowed values directly on the field. Protean enforces them on construction and on every assignment.

```
from protean import Aggregate, Domain, Entity
from protean.fields import Float, HasMany, Identifier, Integer, String

domain = Domain(name="AlwaysValidFields")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Float(required=True, min_value=0.01)
```

These constraints catch the most basic errors immediately:

```
from protean.exceptions import ValidationError


def show_field_checks():
    # Missing required field → ValidationError
    try:
        Order()  # customer_id is required
    except ValidationError as exc:
        print(exc.messages)  # {'customer_id': ['is required']}

    # Type violation → ValidationError
    try:
        OrderItem(product_name="Widget", quantity="abc", unit_price=10.0)
    except ValidationError as exc:
        print(exc.messages)  # {'quantity': ['Input should be a valid integer, ...']}

    # Range violation → ValidationError
    try:
        OrderItem(product_name="Widget", quantity=0, unit_price=10.0)
    except ValidationError as exc:
        print(exc.messages)  # quantity must be >= 1

    # Even after construction, assignments are checked
    item = OrderItem(product_name="Widget", quantity=1, unit_price=10.0)
    try:
        item.unit_price = -5.0  # min_value is 0.01
    except ValidationError as exc:
        print(exc.messages)  # {'unit_price': ['Input should be greater than ...']}
```

Field constraints are **declarative**, visible right in the field definition, enforced automatically, never forgotten.

**What belongs here:** Type checks, required-ness, string length limits, numeric ranges, enumerated choices.

**What doesn't:** Business rules, format patterns for domain concepts, cross-field validation.

______________________________________________________________________

## Layer 2: Value object invariants

Some concepts deserve their own validation. An email address isn't just a string. It has structure. A monetary amount isn't just a float. It has a currency and rules about sign. When a concept has internal rules, wrap it in a **value object** with invariants.

```
from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Float, String

domain = Domain(name="AlwaysValidValueObjects")


class Money(ValueObject):
    amount: Float(required=True)
    currency: String(required=True, max_length=3)

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Amount cannot be negative"]})

    @invariant.post
    def currency_must_be_recognized(self):
        valid = {"USD", "EUR", "GBP", "JPY", "CAD"}
        if self.currency not in valid:
            raise ValidationError(
                {"currency": [f"Unrecognized currency: {self.currency}"]}
            )
```

Now use the `Money` value object in the Order:

```
from protean.fields import HasMany, Identifier, Integer
from protean.fields import ValueObject as ValueObjectField


class Order(Aggregate):
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    total = ValueObjectField(Money)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Float(required=True, min_value=0.01)
```

The `Money` value object validates itself at construction. If someone tries to create `Money(amount=-5, currency="XYZ")`, the invariants fire immediately, before the value ever reaches the aggregate.

```
def show_money_checks():
    # Invalid at construction → ValidationError
    try:
        Money(amount=-5, currency="USD")
    except ValidationError as exc:
        print(exc.messages)  # {'amount': ['Amount cannot be negative']}

    try:
        Money(amount=10, currency="XYZ")
    except ValidationError as exc:
        print(exc.messages)  # {'currency': ['Unrecognized currency: XYZ']}

    # The value object checks itself while it is built, before the assignment
    # runs. Here the currency field's max_length rejects "FAKE".
    order = Order(customer_id="cust-1")
    try:
        order.total = Money(amount=50, currency="FAKE")
    except ValidationError as exc:
        print(exc.messages)  # {'currency': ['String should have at most 3 characters']}
```

Value object invariants are **context-free**. An `Email` is either valid or not, regardless of which aggregate uses it. This eliminates duplication. The format rule is defined in one place and reused everywhere.

**What belongs here:** Format patterns (email, phone, SKU), internal consistency (end date after start date), concept-level rules (non-negative money).

**What doesn't:** Business rules about how the value is used in context ("discount cannot exceed order total").

______________________________________________________________________

## Layer 3: Aggregate invariants

Business rules that span multiple fields or entities within the aggregate. These rules define what makes an Order *valid* as a business concept: beyond having fields of the right types, the Order must be internally consistent.

```
# fragment
from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Float, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="AlwaysValidAggregates")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    total = ValueObjectField(Money)
    items = HasMany("OrderItem")

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status != "draft" and not self.items:
            raise ValidationError({"items": ["Order must have at least one item"]})

    @invariant.post
    def total_must_match_items(self):
        if self.items and self.total:
            expected = sum(item.quantity * item.unit_price for item in self.items)
            if abs(self.total.amount - expected) > 0.01:
                message = (
                    f"Total {self.total.amount} does not match items total {expected}"
                )
                raise ValidationError({"total": [message]})


class OrderItem(Entity, part_of=Order):
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Float(required=True, min_value=0.01)
```

These invariants run automatically:

```
def show_invariant_checks():
    # After construction
    try:
        Order(
            customer_id="cust-1",
            status="confirmed",  # not draft, but no items → ValidationError
        )
    except ValidationError as exc:
        print(exc.messages["items"])  # ['Order must have at least one item']

    # After every field assignment
    order = Order(customer_id="cust-1")
    try:
        order.status = "confirmed"  # triggers post-invariants → checks items
    except ValidationError as exc:
        print(exc.messages["items"])  # ['Order must have at least one item']

    # Recursively through child entities
    order.add_items(OrderItem(product_name="Widget", quantity=2, unit_price=10.0))
    # Post-invariants run on the aggregate root, checking all rules
    order.status = "confirmed"  # Now valid: the order has an item
    return order
```

### Batching changes with `atomic_change`

Sometimes multiple changes are individually invalid but collectively valid. Protean provides `atomic_change` for this:

```
from protean.core.aggregate import atomic_change


def change_total_and_items():
    order = Order(
        customer_id="cust-1",
        total=Money(amount=20.0, currency="USD"),
        items=[OrderItem(product_name="Widget", quantity=2, unit_price=10.0)],
    )

    with atomic_change(order):
        order.total = Money(amount=120.0, currency="USD")  # Would fail alone
        order.add_items(OrderItem(product_name="Gadget", quantity=4, unit_price=25.0))
    # Invariants checked ONCE on exit -- both changes valid together
    return order
```

Inside the block, invariant checks are suspended. A pre-check runs on entry and a post-check runs on exit. If the final state is invalid, a `ValidationError` is raised.

**What belongs here:** Cross-field consistency, state machine guards, collection rules ("at least one item"), aggregate-level business rules.

**What doesn't:** Authorization checks, cross-aggregate constraints, context-dependent rules.

______________________________________________________________________

## Layer 4: Handler and service guards

Some rules depend on context: who is making the request, what time it is, what state other aggregates are in. You write these rules in command handlers, application services, or domain services, outside the aggregate.

```
from datetime import UTC, datetime

from protean import handle
from protean.fields import Identifier, String
from protean.utils.globals import current_domain


class CancelOrder(Command, part_of=Order):
    order_id: Identifier(required=True)
    cancelled_by: Identifier(required=True)
    cancelled_by_role: String(required=True)
    reason: String(max_length=500)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)

        # Guard: authorization
        if (
            command.cancelled_by_role != "admin"
            and command.cancelled_by != order.customer_id
        ):
            raise ValidationError(
                {"authorization": ["Only the customer or an admin can cancel"]}
            )

        # Guard: time-based business rule
        if order.placed_at:
            hours = (datetime.now(UTC) - order.placed_at).total_seconds() / 3600
            if hours > 24:
                raise ValidationError(
                    {"timing": ["Orders cannot be cancelled after 24 hours"]}
                )

        # Delegate to aggregate (which has its own Layer 3 invariants)
        order.cancel(command.reason)
        repo.add(order)
```

**What belongs here:** Authorization ("only admins can..."), time-based rules, cross-aggregate constraints, external state checks.

**What doesn't:** Field validation, value format rules, single-aggregate business rules. Those belong in lower layers where they protect *every* code path, not just the handler.

______________________________________________________________________

## How it works

Protean enforces the always-valid guarantee by intercepting every field assignment.

When you write `order.status = "confirmed"`, Protean's `__setattr__` implementation does more than set a field:

1. **Pre-invariants** (`@invariant.pre`) run on the aggregate root: the guards that must hold *before* the change is allowed.
1. **Field validation** runs: type checking, constraints, custom validators.
1. **The field is set.**
1. **Post-invariants** (`@invariant.post`) run on the aggregate root: the rules that must hold *after* the change.

If any step fails, the change is rolled back. The aggregate stays in its previous valid state.

This enforcement is **recursive**. When invariants run on the aggregate root, Protean also walks all associated entities (via `HasOne` and `HasMany`) and runs their invariants too. A child entity deep within the cluster cannot silently violate its own rules.

```
order.status = "confirmed"
    │
    ├── Run @invariant.pre on Order
    ├── Validate "confirmed" against field constraints
    ├── Set the field
    ├── Run @invariant.post on Order
    │     ├── must_have_items_when_placed()
    │     └── total_must_match_items()
    └── Run @invariant.post on each OrderItem
          └── quantity_and_subtotal_consistent()
```

______________________________________________________________________

## What this means for your code

The always-valid guarantee changes how you write and think about domain code:

- **No `validate()` calls**: You never need to remember to validate before saving. The aggregate cannot accept invalid state.
- **Named methods are safe**: A method like `order.place()` can modify multiple fields. Invariants check each assignment for inconsistency, or you use `atomic_change` for coordinated mutations.
- **Handlers can't corrupt state**: Even if a command handler sets fields directly rather than using named methods, invariants still fire.
- **Tests are simpler**: Test business rules by directly setting fields and asserting that `ValidationError` is raised. No need to go through the full handler stack.
- **Invalid data is caught at the boundary**: Field constraints on commands catch bad data before handlers even run. Value object invariants catch format errors at construction. Aggregate invariants catch business rule violations immediately. Each layer pushes validation as early as possible.

______________________________________________________________________

## Further reading

- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Detailed pattern guide with anti-patterns and decision table for which layer to use.
- [Invariants (concept)](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): Why invariants are fundamental to DDD and how they define aggregate boundaries.
- [Validations (guide)](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md): How-to for field constraints and custom validators.
- [Invariants (guide)](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): How-to for implementing pre/post invariants and using `atomic_change`.

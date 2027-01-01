# Chapter 4: Business Rules and Invariants

We add invariants to our Order aggregate so that orders cannot be empty, and shipped orders cannot be modified.

## Post-Invariants: Validating State

Let's add a rule: every order must have at least one item. A **post-invariant** is checked *after every state change*, on creation and on every subsequent mutation:

```
# fragment
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)

    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        """Add an item to this order."""
        self.items.append(
            OrderItem(
                book_title=book_title,
                quantity=quantity,
                unit_price=unit_price,
            )
        )

    def confirm(self):
        """Confirm the order for processing."""
        self.status = OrderStatus.CONFIRMED

    def ship(self):
        """Mark the order as shipped."""
        self.status = OrderStatus.SHIPPED


    @invariant.post
    def order_must_have_items(self):
        if not self.items or len(self.items) == 0:
            raise ValidationError(
                {"_entity": ["An order must contain at least one item"]}
            )

    @invariant.post
    def confirmed_order_must_have_multiple_items_or_quantity(self):
        if self.status == OrderStatus.CONFIRMED:
            total_quantity = sum(item.quantity for item in self.items)
            if total_quantity < 1:
                raise ValidationError(
                    {"_entity": ["A confirmed order must have at least 1 item"]}
                )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )
```

The `order_must_have_items` invariant runs whenever the Order is created or modified. If the items list is empty, it rejects the change:

```
>>> Order(customer_name="Alice")
ValidationError: {'_entity': ['An order must contain at least one item']}
```

Notice that the invariant runs automatically. We don't call it ourselves. Protean guarantees that the aggregate is always in a valid state.

## Aggregate Methods

Rather than mutating aggregate fields directly, we encapsulate behavior in methods:

```
# fragment
    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        """Add an item to this order."""
        self.items.append(
            OrderItem(
                book_title=book_title,
                quantity=quantity,
                unit_price=unit_price,
            )
        )

    def confirm(self):
        """Confirm the order for processing."""
        self.status = OrderStatus.CONFIRMED

    def ship(self):
        """Mark the order as shipped."""
        self.status = OrderStatus.SHIPPED
```

Methods become the **public API** of the aggregate. External code calls `order.confirm()` rather than `order.status = "CONFIRMED"`. This keeps business logic inside the aggregate where invariants can enforce it.

## Pre-Invariants: Guarding Transitions

A **pre-invariant** is checked *before* state changes are applied. We use it to prevent invalid operations:

```
# fragment
    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )
```

The pre-invariant rejects any change to an order once the order has been shipped:

```
>>> order.ship()
>>> order.customer_name = "Bob"
ValidationError: {'_entity': ['Cannot modify an order that has been shipped']}
```

## Putting It Together

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)

        # --- Field-level validation ---
        print("=== Field Validation ===")
        try:
            Order(customer_name="")  # required field is empty
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        try:
            Order(customer_name="Alice", status="INVALID_STATUS")  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        # --- Invariant: order must have items ---
        print("\n=== Post-Invariant: Must Have Items ===")
        try:
            Order(customer_name="Alice")
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        # --- Using aggregate methods ---
        print("\n=== Aggregate Methods ===")
        order = Order(
            customer_name="Alice",
            items=[
                OrderItem(
                    book_title="The Great Gatsby",
                    quantity=1,
                    unit_price=Money(amount=12.99),
                ),
            ],
        )
        # Add more items using the aggregate method
        order.add_item("Brave New World", 2, Money(amount=14.99))

        print(f"Order: {order.customer_name}, {len(order.items)} items")
        print(f"Status: {order.status.value}")

        # Confirm the order
        order.confirm()
        print(f"After confirm: {order.status.value}")

        # Ship the order
        order.ship()
        print(f"After ship: {order.status.value}")

        # --- Pre-Invariant: cannot modify shipped order ---
        print("\n=== Pre-Invariant: Cannot Modify Shipped ===")
        try:
            order.customer_name = "Bob"  # Any mutation triggers pre-check
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        print("\nAll checks passed!")
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run it:

```
$ python bookshelf.py
=== Field Validation ===
Caught: {'customer_name': ['is required']}
Caught: {'status': ["Value 'INVALID_STATUS' is not a valid choice. ..."]}

=== Post-Invariant: Must Have Items ===
Caught: {'_entity': ['An order must contain at least one item']}

=== Aggregate Methods ===
Order: Alice, 2 items
Status: PENDING
After confirm: CONFIRMED
After ship: SHIPPED

=== Pre-Invariant: Cannot Modify Shipped ===
Caught: {'_entity': ['Cannot modify an order that has been shipped']}

All checks passed!
```

Protean enforces every rule automatically, so the aggregate never enters an invalid state.

## What We Built

- **Post-invariants** (`@invariant.post`) that validate state after every change, keeping the aggregate always consistent.
- **Pre-invariants** (`@invariant.pre`) that guard state transitions, preventing invalid operations.
- **Aggregate methods** that encapsulate business logic and serve as the public API for state changes.

We now have a rich domain model with aggregates, entities, value objects, and business rules.

DDD Milestone

You have built a complete **DDD domain model**, aggregates, entities, value objects, and invariants. These concepts are the foundation for every Protean application, regardless of architecture.

If you are following the **DDD** pathway, read [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) next. That guide shows you how to wire use cases. See the [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md) for the full reading order.

The remaining chapters send requests through Commands and add Projections for separate read models.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

bookshelf.py after chapter 4

```
from enum import Enum

from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain()


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)

    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        """Add an item to this order."""
        self.items.append(
            OrderItem(
                book_title=book_title,
                quantity=quantity,
                unit_price=unit_price,
            )
        )

    def confirm(self):
        """Confirm the order for processing."""
        self.status = OrderStatus.CONFIRMED

    def ship(self):
        """Mark the order as shipped."""
        self.status = OrderStatus.SHIPPED


    @invariant.post
    def order_must_have_items(self):
        if not self.items or len(self.items) == 0:
            raise ValidationError(
                {"_entity": ["An order must contain at least one item"]}
            )

    @invariant.post
    def confirmed_order_must_have_multiple_items_or_quantity(self):
        if self.status == OrderStatus.CONFIRMED:
            total_quantity = sum(item.quantity for item in self.items)
            if total_quantity < 1:
                raise ValidationError(
                    {"_entity": ["A confirmed order must have at least 1 item"]}
                )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )





type OrderItemId = str


class OrderItem(Entity, part_of=Order):
    order_item_id: OrderItemId = auto(identifier=True)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price: Money


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)

        # --- Field-level validation ---
        print("=== Field Validation ===")
        try:
            Order(customer_name="")  # required field is empty
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        try:
            Order(customer_name="Alice", status="INVALID_STATUS")  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        # --- Invariant: order must have items ---
        print("\n=== Post-Invariant: Must Have Items ===")
        try:
            Order(customer_name="Alice")
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        # --- Using aggregate methods ---
        print("\n=== Aggregate Methods ===")
        order = Order(
            customer_name="Alice",
            items=[
                OrderItem(
                    book_title="The Great Gatsby",
                    quantity=1,
                    unit_price=Money(amount=12.99),
                ),
            ],
        )
        # Add more items using the aggregate method
        order.add_item("Brave New World", 2, Money(amount=14.99))

        print(f"Order: {order.customer_name}, {len(order.items)} items")
        print(f"Status: {order.status.value}")

        # Confirm the order
        order.confirm()
        print(f"After confirm: {order.status.value}")

        # Ship the order
        order.ship()
        print(f"After ship: {order.status.value}")

        # --- Pre-Invariant: cannot modify shipped order ---
        print("\n=== Pre-Invariant: Cannot Modify Shipped ===")
        try:
            order.customer_name = "Bob"  # Any mutation triggers pre-check
        except ValidationError as e:
            print(f"Caught: {e.messages}")

        print("\nAll checks passed!")
```

## Next

[Chapter 5: Commands and Handlers →](https://docs.proteanhq.com/dev/tutorials/bookshelf/05-commands/index.md)

# Domain services

DDD CQRS ES

Here is how to define a domain service, give it invariants and call it from a handler. To learn when an operation needs a domain service, see [Domain Services](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md).

## Define the service

Subclass `DomainService`, and list the aggregates it works on in `part_of`. The list is required and holds two or more aggregates. Put the logic for a single aggregate on the aggregate itself.

Change only one aggregate, the primary one, and read the others. [Domain Services change one aggregate](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/#domain-services-change-one-aggregate) explains how the other aggregates follow.

Write the service in one of three forms. [Choosing a form](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/#choosing-a-form) compares them.

### Write class methods for a service with no invariants

Each class method takes everything the operation needs. This one checks the stock itself and returns the order:

```
# fragment
class OrderPlacementService(DomainService, part_of=[Order, Inventory]):
    @classmethod
    def place_order(cls, order, inventories):
        for product_id, quantity in order.quantities_by_product().items():
            inventory = next(
                (i for i in inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})

        order.confirm()
        return order
```

Call the method on the class, and pass an aggregate as the first argument:

```
# fragment
OrderPlacementService.place_order(order, inventories)
```

Protean does not run the service's invariants around a class method. Use one of the next two forms for a service with invariants.

### Write instance methods for several operations

Pass the aggregates to the constructor, and write one method for each operation:

```
# fragment
class OrderPlacementService(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, inventories)

        self.order = order
        self.inventories = inventories

    def place_order(self):
        self.order.confirm()

    @invariant.pre
    def inventory_should_have_sufficient_stock(self):
        for product_id, quantity in self.order.quantities_by_product().items():
            inventory = next(
                (i for i in self.inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})
```

Create the service, and call the method on the instance:

```
# fragment
service = OrderPlacementService(order, inventories)
service.place_order()
```

### Write a callable class for one operation

Put the operation in `__call__`:

```
# fragment
class place_order(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, inventories)

        self.order = order
        self.inventories = inventories

    def __call__(self):
        self.order.confirm()

    @invariant.pre
    def inventory_should_have_sufficient_stock(self):
        for product_id, quantity in self.order.quantities_by_product().items():
            inventory = next(
                (i for i in self.inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})
```

```
# fragment
service = place_order(order, inventories)
service()
```

## Add invariants

Mark a method with `@invariant.pre` to check the aggregates before the operation runs. Mark it with `@invariant.post` to check them after the operation. When a `pre` invariant fails, the call raises `ValidationError` and the operation never runs.

Write a rule here only when it needs more than one aggregate. A rule on a single aggregate belongs in [that aggregate](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md).

Protean checks the invariants around each public method and `__call__`. Follow these rules for the methods of the service:

- Start the name of a helper method with `_`, so that a call to it runs no checks.
- Put no decorator built with `functools.wraps` on a public method. Protean runs no checks around such a method. Decorate a `_` helper, and call it from the public method.
- Write the operation as a plain `def` with no `yield`. On an `async def` or generator method, the `post` invariants run before the body.

The DomainService reference lists the methods that Protean wraps.

## Call the service from a handler

Load the aggregates from their repositories, call the service, and save only the primary aggregate:

```
# fragment
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order_repo = current_domain.repository_for(Order)
        inventory_repo = current_domain.repository_for(Inventory)

        order = order_repo.get(command.order_id)
        if order.status == OrderStatus.CONFIRMED:
            # A repeated PlaceOrder would raise OrderConfirmed a second time.
            return

        # Load the stock record of each ordered product. A product with no
        # record is left out, and the service rejects the order.
        inventories = []
        for product_id in order.quantities_by_product():
            found = inventory_repo.query.filter(product_id=product_id).all()
            inventories.extend(found.items)

        # Invoke the domain service. The invariants run here
        service = place_order(order, inventories)
        service()

        # Persist only the primary aggregate
        order_repo.add(order)
```

An event handler reacts to `OrderConfirmed` and issues a command to each inventory, which reserves the stock in its own transaction. [Chapter 13 of the tutorial](https://docs.proteanhq.com/dev/tutorials/bookshelf/13-domain-services/index.md) builds that part of the flow.

Check the stock again in the inventory's command handler before it reserves. The service reads the inventory as it was loaded, so two orders placed at the same time can both pass its check.

## Put the parts together

This service has two `pre` and two `post` invariants. It confirms the order, and the `OrderConfirmed` event lists each ordered product and quantity:

```
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from protean import (
    Aggregate,
    Domain,
    DomainService,
    Entity,
    Event,
    ValueObject,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain()

type OrderId = str


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)
    status: OrderStatus = OrderStatus.PENDING
    payment_id: str | None = None

    @invariant.post
    def order_should_contain_items(self):
        if not self.items or len(self.items) == 0:
            raise ValidationError({"_entity": ["Order must contain at least one item"]})

    def quantities_by_product(self) -> dict[str, int]:
        """Total quantity per product, adding up lines for the same product."""
        totals: dict[str, int] = {}
        for item in self.items:
            totals[item.product_id] = totals.get(item.product_id, 0) + item.quantity
        return totals

    def confirm(self):
        self.status = OrderStatus.CONFIRMED
        self.raise_(
            OrderConfirmed(
                order_id=self.order_id,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
                confirmed_at=datetime.now(UTC),
            )
        )


class OrderConfirmed(Event, part_of=Order):
    order_id: OrderId
    items: list[dict[str, Any]] = field(default_factory=list)
    confirmed_at: datetime


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int
    price: float | None = None


class Warehouse(ValueObject, part_of="Inventory"):
    location: str | None = None
    contact: str | None = None


class StockReserved(Event, part_of="Inventory"):
    product_id: str
    quantity: int
    reserved_at: datetime


class Inventory(Aggregate):
    product_id: str
    quantity: int
    warehouse: Warehouse | None = None

    def reserve_stock(self, quantity: int):
        self.quantity -= quantity
        self.raise_(
            StockReserved(
                product_id=self.product_id,
                quantity=quantity,
                reserved_at=datetime.now(UTC),
            )
        )


class place_order(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, inventories)

        self.order = order
        self.inventories = inventories

    def __call__(self):
        self.order.confirm()

    @invariant.pre
    def inventory_should_have_sufficient_stock(self):
        for product_id, quantity in self.order.quantities_by_product().items():
            inventory = next(
                (i for i in self.inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})

    @invariant.pre
    def order_payment_method_should_be_valid(self):
        if not self.order.payment_id:
            raise ValidationError(
                {"_service": ["Order must have a valid payment method"]}
            )

    @invariant.post
    def order_should_be_confirmed(self):
        if self.order.status != OrderStatus.CONFIRMED:
            raise ValidationError({"_service": ["Order was not confirmed"]})

    @invariant.post
    def confirmation_should_list_every_ordered_item(self):
        confirmations = [e for e in self.order._events if isinstance(e, OrderConfirmed)]
        ordered = self.order.quantities_by_product()
        listed: dict[str, int] = {}
        for line in confirmations[-1].items if confirmations else []:
            listed[line["product_id"]] = (
                listed.get(line["product_id"], 0) + line["quantity"]
            )

        if listed != ordered:
            raise ValidationError(
                {"_service": ["The confirmation does not list every ordered item"]}
            )
```

The last invariant checks that the event lists every ordered item, because an item missing from the event would never be reserved.

______________________________________________________________________

See also

**Concept overview:** [Domain Services](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md): When and why to use domain services for cross-aggregate business logic.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules enforced on aggregates, entities, and domain services.
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): How state changes work inside aggregates.
- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): Orchestrating state changes from commands.
- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): Coordinating use cases.

**Patterns:**

- [One Aggregate per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Why domain services persist only one aggregate.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping business logic in the domain, not handlers.
- [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md): Choosing the right orchestration layer.

"""Strict-typed sample domain: it must pass ``mypy --strict`` with no errors.

Written in the canonical typed-annotation style, it exercises the surface the
framework generates: field declarations, construction by keyword, handlers,
the query and dispatch path, repositories, views and caches.
"""

from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    DomainService,
    Entity,
    Event,
    EventHandler,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Upcaster,
    ValueObject,
    current_domain,
    handle,
    read,
)
from protean.core.aggregate import apply
from protean.fields import auto, field

shop = Domain(name="Shop")


class Money(ValueObject, domain=shop):
    amount: float
    currency: str = field(max_length=3, default="USD")


class LineItem(Entity, part_of="Order", domain=shop):
    sku: str
    quantity: int
    price: Money


class OrderPlaced(Event, part_of="Order", domain=shop):
    order_id: str
    customer: str
    total: float
    details: dict[str, Any] | list[Any] = field(default_factory=dict)


class Order(Aggregate, domain=shop):
    customer: str = field(max_length=50)
    status: str = "DRAFT"
    tags: list[str] = field(default_factory=list)
    discount: Money | None = None
    items: list[LineItem] = field(default_factory=list)

    def total(self) -> float:
        return sum(item.price.amount * item.quantity for item in self.items)

    def place(self) -> None:
        self.status = "PLACED"
        self.raise_(
            OrderPlaced(order_id=self.id, customer=self.customer, total=self.total())
        )


class PlaceOrder(Command, part_of=Order, domain=shop):
    customer: str
    skus: list[str] = field(default_factory=list)


class OrderCommandHandler(CommandHandler, part_of=Order, domain=shop):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(customer=command.customer)
        for sku in command.skus:
            order.items.append(LineItem(sku=sku, quantity=1, price=Money(amount=10.0)))
        order.place()
        current_domain.repository_for(Order).add(order)
        return order.id


class OrderAudit(EventHandler, part_of=Order, domain=shop):
    @handle("$any")
    def record(self, event: Any) -> None: ...


class OrderSummary(Projection, domain=shop):
    order_id: str = auto(identifier=True)
    customer: str
    total: float | None = None


class OrderSummaryProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order], domain=shop
):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        summary = OrderSummary(
            order_id=event.order_id, customer=event.customer, total=event.total
        )
        current_domain.repository_for(OrderSummary).add(summary)


class GetOrderSummary(Query, part_of=OrderSummary, domain=shop):
    order_id: str


class OrderSummaryQueries(QueryHandler, part_of=OrderSummary, domain=shop):
    @read(GetOrderSummary)
    def get(self, query: GetOrderSummary) -> OrderSummary:
        return current_domain.view_for(OrderSummary).get(query.order_id)


class WalletOpened(Event, part_of="Wallet", domain=shop):
    __version__ = 2

    wallet_id: str
    owner: str


class Wallet(Aggregate, event_sourced=True, domain=shop):
    owner: str | None = None
    balance: float = 0.0

    @classmethod
    def open(cls, owner: str) -> "Wallet":
        wallet = cls._create_new()
        wallet.raise_(WalletOpened(wallet_id=wallet.id, owner=owner))
        return wallet

    @apply
    def opened(self, event: WalletOpened) -> None:
        self.id = event.wallet_id
        self.owner = event.owner
        self.balance = 0.0


class UpcastWalletOpened(
    Upcaster, event_type=WalletOpened, from_version=1, to_version=2, domain=shop
):
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


class Checkout(DomainService, part_of=[Order, Wallet], domain=shop):
    def __init__(self, order: Order, wallet: Wallet) -> None:
        super().__init__(order, wallet)
        self.order = order
        self.wallet = wallet

    def __call__(self) -> bool:
        return self.wallet.balance >= self.order.total()


def place(customer: str) -> str:
    return str(shop.process(PlaceOrder(customer=customer, skus=["A1"])))


def summary_for(order_id: str) -> OrderSummary:
    view = shop.view_for(OrderSummary)
    rows = view.query.filter(customer="Ada").order_by("order_id").all()
    if rows.total > 0:
        return view.get(order_id)
    found: OrderSummary = shop.dispatch(GetOrderSummary(order_id=order_id))
    return found

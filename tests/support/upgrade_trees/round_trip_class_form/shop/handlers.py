from protean import (
    ApplicationService,
    CommandHandler,
    DatabaseModel,
    DomainService,
    EventHandler,
    Repository,
    Subscriber,
    Upcaster,
)
from protean.utils.mixins import handle
from shop.messages import OrderPlaced, PlaceOrder
from shop.orders import Customer, Order


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        return command.order_id


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def placed(self, event):
        return event.order_id


class OrderService(ApplicationService, part_of=Order):
    def status(self):
        return "ok"


class Pricing(DomainService, part_of=[Order, Customer]):
    def price(self):
        return 0


class OrderRepository(Repository, part_of=Order):
    def recent(self):
        return []


class OrderModel(DatabaseModel, part_of=Order, schema_name="orders"):
    pass


class UpcastOrderPlaced(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        return data


class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, payload: dict) -> None:
        return None

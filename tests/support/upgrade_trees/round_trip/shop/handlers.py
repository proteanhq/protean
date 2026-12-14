from protean.utils.mixins import handle
from shop.domain import shop
from shop.messages import OrderPlaced, PlaceOrder
from shop.orders import Customer, Order


@shop.command_handler(part_of=Order)
class OrderCommandHandler:
    @handle(PlaceOrder)
    def place(self, command):
        return command.order_id


@shop.event_handler(part_of=Order)
class OrderEventHandler:
    @handle(OrderPlaced)
    def placed(self, event):
        return event.order_id


@shop.application_service(part_of=Order)
class OrderService:
    def status(self):
        return "ok"


@shop.domain_service(part_of=[Order, Customer])
class Pricing:
    def price(self):
        return 0


@shop.repository(part_of=Order)
class OrderRepository:
    def recent(self):
        return []


@shop.database_model(part_of=Order, schema_name="orders")
class OrderModel:
    pass


@shop.upcaster(event_type=OrderPlaced, from_version=1, to_version=2)
class UpcastOrderPlaced:
    def upcast(self, data: dict) -> dict:
        return data


@shop.subscriber(stream="payments")
class PaymentSubscriber:
    def __call__(self, payload: dict) -> None:
        return None

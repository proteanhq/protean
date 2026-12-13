from protean.fields import Identifier, String
from protean.utils.mixins import handle, read
from shop.domain import shop
from shop.messages import OrderPlaced
from shop.orders import Order


@shop.projection
class OrderSummary:
    order_id = Identifier(identifier=True)
    status = String()


@shop.projector(projector_for=OrderSummary, aggregates=[Order])
class OrderSummaryProjector:
    @handle(OrderPlaced)
    def placed(self, event):
        return event.order_id


@shop.query(part_of=OrderSummary)
class GetSummary:
    order_id = Identifier()


@shop.query_handler(part_of=OrderSummary)
class SummaryQueryHandler:
    @read(GetSummary)
    def get(self, query):
        return query.order_id


@shop.process_manager(stream_categories=["shop::order"])
class Fulfilment:
    order_id = Identifier()

    @handle(OrderPlaced, start=True, correlate="order_id")
    def started(self, event):
        self.order_id = event.order_id

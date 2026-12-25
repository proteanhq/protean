from protean import ProcessManager, Projection, Projector, Query, QueryHandler
from protean.fields import auto
from protean.utils.mixins import handle, read
from shop.messages import OrderPlaced
from shop.orders import Order


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = None


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def placed(self, event):
        return event.order_id


class GetSummary(Query, part_of=OrderSummary):
    order_id: str | None = None


class SummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetSummary)
    def get(self, query):
        return query.order_id


class Fulfilment(ProcessManager, stream_categories=["shop::order"]):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def started(self, event):
        self.order_id = event.order_id

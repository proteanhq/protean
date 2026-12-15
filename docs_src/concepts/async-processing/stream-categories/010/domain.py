from protean import Aggregate, Domain, EventHandler, Projection, Projector
from protean.fields import Identifier

domain = Domain(name="ecommerce")


# --8<-- [start:multiple_handlers]
class Order(Aggregate): ...


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)


class OrderNotificationHandler(EventHandler, part_of=Order): ...


class OrderAnalyticsHandler(EventHandler, part_of=Order): ...


class OrderSummaryProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order]
): ...


# --8<-- [end:multiple_handlers]

domain.init()

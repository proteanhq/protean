# --8<-- [start:chain]
from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.core.aggregate import apply
from protean.fields import Float, Identifier, String
from protean.utils.mixins import handle

domain = Domain(name="Ordering")


# v1: original schema
# v2: added currency
# v3: renamed amount → total_amount


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id = Identifier(required=True)
    total_amount = Float(required=True)
    currency = String(required=True)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data


# --8<-- [end:chain]


# --8<-- [start:aggregate]
class Order(Aggregate, event_sourced=True):
    order_id = Identifier(identifier=True)
    total_amount = Float()
    currency = String()

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        # Always receives current v3 schema
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency


# --8<-- [end:aggregate]


# --8<-- [start:handler]
revenue_by_currency: dict[str, float] = {}


def record_revenue(amount: float, currency: str) -> None:
    revenue_by_currency[currency] = revenue_by_currency.get(currency, 0.0) + amount


class AnalyticsHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Always receives current schema, even for historical replays
        record_revenue(event.total_amount, event.currency)


# --8<-- [end:handler]

domain.init()

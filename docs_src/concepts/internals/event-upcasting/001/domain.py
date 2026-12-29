# --8<-- [start:events]
from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import auto

domain = Domain(name="Ordering")


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: str
    total_amount: float
    currency: str


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    total_amount: float | None = None
    currency: str | None = None

    @apply
    def placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency


# --8<-- [end:events]


# --8<-- [start:registration]
class AddCurrency(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data):
        data["currency"] = "USD"
        return data


class RenameAmount(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data):
        data["total_amount"] = data.pop("amount")
        return data


# --8<-- [end:registration]

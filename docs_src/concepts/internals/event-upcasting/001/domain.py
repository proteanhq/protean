# --8<-- [start:events]
from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: Identifier(required=True)
    total_amount: Float(required=True)
    currency: String(required=True)


class Order(Aggregate, event_sourced=True):
    order_id: Identifier(identifier=True)
    total_amount: Float()
    currency: String()

    @apply
    def placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency


# --8<-- [end:events]


# --8<-- [start:registration]
# Decorator syntax
class AddCurrency(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data):
        data["currency"] = "USD"
        return data


# Direct registration (e.g. in test fixtures)
class RenameAmount(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data):
        data["total_amount"] = data.pop("amount")
        return data


# --8<-- [end:registration]

"""A domain with only info diagnostics that gates on info through ``[lint].level``.

It has the diagnostics of test27: one EVENT_WITHOUT_DATA info and no warnings.
It sets ``[lint].level = "info"``, so ``protean check`` exits 1 on the info
finding.
"""

from protean import Domain
from protean.fields import String
from protean.utils.mixins import handle

domain = Domain(name="TEST33")
domain.config["lint"] = {"level": "info"}


@domain.aggregate
class Order:
    name = String(max_length=100)


@domain.command(part_of=Order)
class PlaceOrder:
    name = String(required=True)


@domain.event(part_of=Order)
class OrderNudged:
    pass


@domain.command_handler(part_of=Order)
class OrderHandler:
    @handle(PlaceOrder)
    def place(self, command):
        pass


@domain.event_handler(part_of=Order)
class OrderEventHandler:
    @handle(OrderNudged)
    def on_nudged(self, event):
        pass

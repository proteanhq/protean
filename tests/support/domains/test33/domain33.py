"""A domain with only info diagnostics that gates on info through ``[lint].level``.

It has the diagnostics of test27: one EVENT_WITHOUT_DATA info and no warnings.
It sets ``[lint].level = "info"``, so ``protean check`` exits 1 on the info
finding.
"""

from protean import Aggregate, Command, CommandHandler, Domain, Event, EventHandler
from protean.fields import field
from protean.utils.mixins import handle

domain = Domain(name="TEST33")
domain.config["lint"] = {"level": "info"}


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class PlaceOrder(Command, part_of=Order):
    name: str


class OrderNudged(Event, part_of=Order):
    pass


class OrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderNudged)
    def on_nudged(self, event):
        pass

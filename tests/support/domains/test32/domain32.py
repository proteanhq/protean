"""A domain with warnings that opts out of warning gating through ``[lint].level``.

It has the diagnostics of test25: AGGREGATE_WITHOUT_COMMAND_HANDLER and
UNUSED_COMMAND warnings, and an EVENT_WITHOUT_DATA info. It sets
``[lint].level = "error"``, so ``protean check`` exits 0 and only errors fail CI.
"""

from protean import Aggregate, Command, Domain, Event
from protean.fields import String

domain = Domain(name="TEST32")
domain.config["lint"] = {"level": "error"}


class Order(Aggregate):
    name = String(max_length=100)


class PlaceOrder(Command, part_of=Order):
    name = String(required=True)


class OrderNudged(Event, part_of=Order):
    pass

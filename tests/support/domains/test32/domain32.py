"""A domain with warnings that opts out of warning gating through ``[lint].level``.

It has the diagnostics of test25: AGGREGATE_WITHOUT_COMMAND_HANDLER and
UNUSED_COMMAND warnings, and an EVENT_WITHOUT_DATA info. It sets
``[lint].level = "error"``, so ``protean check`` exits 0 and only errors fail CI.
"""

from protean import Domain
from protean.fields import String

domain = Domain(name="TEST32")
domain.config["lint"] = {"level": "error"}


@domain.aggregate
class Order:
    name = String(max_length=100)


@domain.command(part_of=Order)
class PlaceOrder:
    name = String(required=True)


@domain.event(part_of=Order)
class OrderNudged:
    pass

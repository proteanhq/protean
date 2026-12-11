"""A domain with a deprecated element and only info-level diagnostics.

- DEPRECATED_ELEMENT (info): ``Order`` is marked ``deprecated``.
- The command handler keeps AGGREGATE_WITHOUT_COMMAND_HANDLER from firing.
- The handled command keeps UNUSED_COMMAND from firing.

``tests/cli/test_check.py`` uses it to show that ``protean check`` reports the
deprecated-element diagnostic.
"""

from protean import Domain
from protean.fields import String
from protean.utils.mixins import handle

domain = Domain(name="TEST28")


@domain.aggregate(deprecated={"since": "0.15", "removal": "1.0"})
class Order:
    name = String(max_length=100)


@domain.command(part_of=Order)
class PlaceOrder:
    name = String(required=True)


@domain.command_handler(part_of=Order)
class OrderHandler:
    @handle(PlaceOrder)
    def place(self, command):
        pass

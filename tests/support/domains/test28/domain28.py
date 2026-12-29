"""A domain with a deprecated element and only info-level diagnostics.

- DEPRECATED_ELEMENT (info): ``Order`` is marked ``deprecated``.
- The command handler keeps AGGREGATE_WITHOUT_COMMAND_HANDLER from firing.
- The handled command keeps UNUSED_COMMAND from firing.

``tests/cli/test_check.py`` uses it to show that ``protean check`` reports the
deprecated-element diagnostic.
"""

from protean import Aggregate, Command, CommandHandler, Domain
from protean.fields import field
from protean.utils.mixins import handle

domain = Domain(name="TEST28")


class Order(Aggregate, deprecated={"since": "0.15", "removal": "1.0"}):
    name: str | None = field(max_length=100, default=None)


class PlaceOrder(Command, part_of=Order):
    name: str


class OrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass

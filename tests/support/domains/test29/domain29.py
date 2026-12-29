"""A domain with a valid, registered upcaster.

An upcaster registers through the standard element lifecycle. Tests use this
domain to show that the upcaster appears in the IR elements index and in
``protean ir show``.
"""

from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import field

domain = Domain(name="TEST29")


class Order(Aggregate, event_sourced=True):
    name: str | None = field(max_length=100, default=None)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    name: str | None = None


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data):
        return data

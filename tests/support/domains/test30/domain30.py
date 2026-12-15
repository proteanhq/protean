"""A domain with a malformed upcaster chain: two upcasters for one step.

Both upcasters target the same event and from_version, so the chain build raises
``ConfigurationError``. ``protean check`` must report it as a structured error
(exit 1) and must not crash with a traceback.
"""

from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import String

domain = Domain(name="TEST30")


class Order(Aggregate, event_sourced=True):
    name = String(max_length=100)


class OrderPlaced(Event, part_of=Order):
    name = String()


class UpcastA(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data):
        return data


class UpcastB(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data):
        return data

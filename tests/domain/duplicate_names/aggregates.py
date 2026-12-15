"""The aggregates that own the messages in ``billing``, ``shipping`` and ``same_module``."""

from protean import Aggregate
from protean.fields import String


class Account(Aggregate):
    name: String()


class Shipment(Aggregate):
    name: String()

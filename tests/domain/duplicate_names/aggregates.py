"""The aggregates that own the messages in ``billing``, ``shipping`` and ``same_module``."""

from protean import Aggregate


class Account(Aggregate):
    name: str | None = None


class Shipment(Aggregate):
    name: str | None = None

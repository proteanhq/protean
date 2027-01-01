"""Each form of ``given()``, with the class a checker gives its result."""

from typing import reveal_type

from protean import Aggregate, Command, Domain, Event, ProcessManager
from protean.testing import given

domain = Domain(name="Typed")


class Order(Aggregate, is_event_sourced=True):
    number: str


class Place(Command, part_of=Order):
    number: str


class Placed(Event, part_of=Order):
    number: str


class Fulfilment(ProcessManager, stream_categories=["order"]):
    number: str


placed = Placed(number="1")

reveal_type(given(Order))  # expect: AggregateResult
reveal_type(given(Order, placed))  # expect: AggregateResult
reveal_type(given(Order).process(Place(number="1")))  # expect: AggregateResult
reveal_type(given(Fulfilment, placed))  # expect: ProcessManagerResult
reveal_type(given(placed))  # expect: EventSequence

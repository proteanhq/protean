"""An event that uses ``Places`` beside another ``Address``, so the import raises."""

from protean import Aggregate, Event, ValueObject

from .shared import Places


class Address(ValueObject):
    line: str


class Voyage(Aggregate):
    label: str


class Moved(Event, part_of=Voyage):
    stops: Places

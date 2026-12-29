from protean import Aggregate, Command, Domain, Event, ValueObject
from protean.fields import field

d = Domain()


class Address(ValueObject):
    city: str | None = None


class Tag(ValueObject):
    label: str | None = None


class Price(ValueObject):
    amount: str | None = None


class Customer(Aggregate):
    home: Address | None = None
    names: list[str] = field(default_factory=list)
    tags: list[Tag] = field(default_factory=list)
    marks: dict[str, Tag] = field(default_factory=dict)


class Rename(Command, part_of=Customer):
    name: str | None = None
    price: Price | None = None
    aliases: list[str] = field(default_factory=list)


class Renamed(Event, part_of=Customer):
    name: str | None = None

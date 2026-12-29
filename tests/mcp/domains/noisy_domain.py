import structlog

from protean import Aggregate, Domain, Event
from protean.fields import field

print("LOADING")
structlog.get_logger("noisy").warning("LOGGED")

domain = Domain(name="NoisyMcp")


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)


class AccountOpened(Event, part_of=Account):
    name: str | None = field(max_length=50, default=None)

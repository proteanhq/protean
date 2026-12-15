import structlog

from protean import Aggregate, Domain, Event
from protean.fields import String

print("LOADING")
structlog.get_logger("noisy").warning("LOGGED")

domain = Domain(name="NoisyMcp")


class Account(Aggregate):
    name = String(max_length=50)


class AccountOpened(Event, part_of=Account):
    name = String(max_length=50)

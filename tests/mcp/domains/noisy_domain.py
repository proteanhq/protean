import structlog

from protean import Domain
from protean.fields import String

print("LOADING")
structlog.get_logger("noisy").warning("LOGGED")

domain = Domain(name="NoisyMcp")


@domain.aggregate
class Account:
    name = String(max_length=50)


@domain.event(part_of=Account)
class AccountOpened:
    name = String(max_length=50)

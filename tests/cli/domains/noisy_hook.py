from protean import Aggregate, Domain
from protean.fields import field

print("LOADING")

domain = Domain(name="NoisyHook")


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)

from protean import Aggregate, Domain
from protean.fields import String

print("LOADING")

domain = Domain(name="NoisyHook")


class Account(Aggregate):
    name = String(max_length=50)

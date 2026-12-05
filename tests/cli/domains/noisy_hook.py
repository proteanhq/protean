from protean import Domain
from protean.fields import String

print("LOADING")

domain = Domain(name="NoisyHook")


@domain.aggregate
class Account:
    name = String(max_length=50)

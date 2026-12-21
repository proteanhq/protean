from protean import Aggregate, Domain
from protean.fields import HasMany, String

domain = Domain(name="McpUnresolved")


class Account(Aggregate):
    name = String(max_length=50)
    lines = HasMany("NoSuchEntity")

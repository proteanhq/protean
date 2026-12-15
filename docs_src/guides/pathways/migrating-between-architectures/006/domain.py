from protean import Aggregate, Domain

domain = Domain(name="Banking")


# --8<-- [start:mixing]
# This aggregate uses event sourcing (full audit trail needed)
class Account(Aggregate, event_sourced=True): ...


# This aggregate uses regular CQRS (simple CRUD is sufficient)
class CustomerProfile(Aggregate): ...


# --8<-- [end:mixing]

domain.init()

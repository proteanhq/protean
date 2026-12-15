from protean import Aggregate, Domain

domain = Domain(name="Ordering")


# --8<-- [start:suppress_checks]
class Order(Aggregate, suppress_checks=("AGGREGATE_NO_INVARIANTS",)): ...


# --8<-- [end:suppress_checks]

domain.init()

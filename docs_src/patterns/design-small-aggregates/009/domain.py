from protean import Aggregate, Domain

domain = Domain(name="SmallAggregatesCorrectReference")


# --8<-- [start:correct]
# Correct: identity reference to another aggregate
class Order(Aggregate):
    customer_id: str  # References Customer


# --8<-- [end:correct]

domain.init()

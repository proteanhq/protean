from protean import Aggregate, Domain
from protean.fields import Identifier

domain = Domain(name="SmallAggregatesCorrectReference")


# --8<-- [start:correct]
# Correct: identity reference to another aggregate
class Order(Aggregate):
    customer_id: Identifier(required=True)  # References Customer


# --8<-- [end:correct]

domain.init()

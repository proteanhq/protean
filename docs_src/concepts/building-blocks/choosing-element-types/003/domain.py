from protean import Aggregate, Domain

domain = Domain(name="ChoosingElementsTooManyAggregates")


# --8<-- [start:too_many_aggregates]
# ❌ Bad: Making every entity an aggregate
class User(Aggregate): ...


class Address(Aggregate): ...  # Should be Value Object


class Phone(Aggregate): ...  # Should be Value Object


# --8<-- [end:too_many_aggregates]

domain.init()

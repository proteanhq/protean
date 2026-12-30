from protean import Domain, Entity
from protean.fields import field

domain = Domain(name="MissingAggregate")


# --8<-- [start:missing_aggregate]
# ❌ Bad: Entity without an aggregate
class Comment(Entity):
    content: str | None = field(max_length=500, default=None)


# Error: Entity needs to be associated with an Aggregate
# --8<-- [end:missing_aggregate]

domain.init()

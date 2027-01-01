from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


# --8<-- [start:order]
class Order(Aggregate):
    description: str | None = field(max_length=100, default=None)
    created_by: str | None = field(max_length=50, default=None)
    updated_by: str | None = field(max_length=50, default=None)


# --8<-- [end:order]


# --8<-- [start:stamp_audit]
from protean.utils.globals import g


@domain.aggregate_enricher
def stamp_audit(aggregate):
    if not hasattr(aggregate, "updated_by"):  # an aggregate without audit fields
        return
    user = g.get("current_user")
    aggregate.updated_by = user
    if aggregate.created_by is None:  # set once, on create
        aggregate.created_by = user


# --8<-- [end:stamp_audit]


# --8<-- [start:save_as]
def save_as_alice(order):
    with domain.domain_context(current_user="alice"):
        domain.repository_for(Order).add(order)


# --8<-- [end:save_as]

domain.init()

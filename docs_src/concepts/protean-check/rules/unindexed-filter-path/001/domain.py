# --8<-- [start:flagged]
from protean import Aggregate, Domain, Index, Repository
from protean.fields import auto, field

domain = Domain(name="app")


class Order(Aggregate, indexes=[Index("status")]):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    reference: str | None = field(max_length=40, default=None)  # not indexed


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        # filters `reference`, which no index covers -> UNINDEXED_FILTER_PATH
        return self.query.filter(reference=reference)

    def open(self):
        # filters `status`, the leading column of Index("status") -> no finding
        return self.query.filter(status="open")


# --8<-- [end:flagged]

domain.init()

from protean import Aggregate, Domain, Index, Repository
from protean.fields import auto, field

domain = Domain(name="app")


# --8<-- [start:suppressed]
class Order(
    Aggregate,
    indexes=[Index("status")],
    suppress_checks=["UNINDEXED_FILTER_PATH"],
):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    reference: str | None = field(max_length=40, default=None)


# --8<-- [end:suppressed]


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        return self.query.filter(reference=reference)

    def open(self):
        return self.query.filter(status="open")


domain.init()

from protean import Aggregate, Domain, Index, Repository
from protean.fields import auto, field

domain = Domain(name="app")


# --8<-- [start:compliant]
class Order(Aggregate, indexes=[Index("status"), Index("reference")]):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    # now indexed -> no finding
    reference: str | None = field(max_length=40, default=None)


# --8<-- [end:compliant]


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        return self.query.filter(reference=reference)

    def open(self):
        return self.query.filter(status="open")


domain.init()

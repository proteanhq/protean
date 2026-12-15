from protean import Aggregate, Domain, Index, Repository
from protean.fields import Identifier, String

domain = Domain(name="app")


# --8<-- [start:compliant]
class Order(Aggregate, indexes=[Index("status"), Index("reference")]):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    reference = String(max_length=40)  # now indexed -> no finding


# --8<-- [end:compliant]


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        return self._dao.filter(reference=reference)

    def open(self):
        return self._dao.filter(status="open")


domain.init()

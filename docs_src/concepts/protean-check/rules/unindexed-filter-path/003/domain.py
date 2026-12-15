from protean import Aggregate, Domain, Index, Repository
from protean.fields import Identifier, String

domain = Domain(name="app")


# --8<-- [start:suppressed]
class Order(
    Aggregate,
    indexes=[Index("status")],
    suppress_checks=["UNINDEXED_FILTER_PATH"],
):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    reference = String(max_length=40)


# --8<-- [end:suppressed]


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        return self._dao.filter(reference=reference)

    def open(self):
        return self._dao.filter(status="open")


domain.init()

# --8<-- [start:flagged]
from protean import Aggregate, Domain, Index, Repository
from protean.fields import Identifier, String

domain = Domain(name="app")


class Order(Aggregate, indexes=[Index("status")]):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    reference = String(max_length=40)  # not indexed


class OrderRepository(Repository, part_of=Order):
    def by_reference(self, reference):
        # filters `reference`, which no index covers -> UNINDEXED_FILTER_PATH
        return self._dao.filter(reference=reference)

    def open(self):
        # filters `status`, the leading column of Index("status") -> no finding
        return self._dao.filter(status="open")


# --8<-- [end:flagged]

domain.init()

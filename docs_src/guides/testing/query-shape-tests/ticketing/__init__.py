# --8<-- [start:domain]
from protean import Aggregate, Domain, Entity, Repository
from protean.fields import field

domain = Domain(name="Shop")


class OrderItem(Entity, part_of="Order"):
    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)


class Ticket(Aggregate):
    title: str = field(max_length=100)
    status: str = field(max_length=20, default="PENDING")


class TicketRepository(Repository, part_of=Ticket):
    def find_pending(self, limit):
        query = self._dao.query.filter(status="PENDING").limit(limit)
        return query.all(with_total=False).items

    def count_pending(self):
        return self._dao.query.filter(status="PENDING").count()


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    status: str = field(max_length=20, default="PENDING")
    total_amount: float = 0.0
    items: list[OrderItem] = field(default_factory=list)


# --8<-- [end:domain]

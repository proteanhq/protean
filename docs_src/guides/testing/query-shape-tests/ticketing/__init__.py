# --8<-- [start:domain]
from protean import Aggregate, Domain, Entity, Repository
from protean.fields import Float, HasMany, Integer, String

domain = Domain(name="Shop")


class OrderItem(Entity, part_of="Order"):
    product_id: String(max_length=50, required=True)
    quantity: Integer(min_value=1, required=True)


class Ticket(Aggregate):
    title: String(max_length=100, required=True)
    status: String(max_length=20, default="PENDING")


class TicketRepository(Repository, part_of=Ticket):
    def find_pending(self, limit):
        query = self._dao.query.filter(status="PENDING").limit(limit)
        return query.all(with_total=False).items

    def count_pending(self):
        return self._dao.query.filter(status="PENDING").count()


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    status: String(max_length=20, default="PENDING")
    total_amount: Float(default=0.0)
    items = HasMany(OrderItem)


# --8<-- [end:domain]

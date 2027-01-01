# --8<-- [start:import]
from protean import Aggregate, ApplicationService, use_case

# --8<-- [end:import]
# isort: split

from protean import Domain, current_domain
from protean.fields import auto, field

domain = Domain(name="Ordering")


# --8<-- [start:service]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[str] = field(default_factory=list)

    @classmethod
    def create(cls, customer_id: str, items: list) -> "Order":
        return cls(customer_id=customer_id, items=items)


class OrderApplicationServices(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id: str, items: list) -> OrderId:
        # Everything inside here runs within a UnitOfWork
        order = Order.create(customer_id=customer_id, items=items)
        current_domain.repository_for(Order).add(order)
        return order.order_id


# --8<-- [end:service]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order_id = OrderApplicationServices().place_order("cust-1", ["book"])
        print(current_domain.repository_for(Order).get(order_id).items)

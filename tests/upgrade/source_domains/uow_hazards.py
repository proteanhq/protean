import httpx

from protean import Domain, UnitOfWork
from protean.fields import String

domain = Domain(name="Scan")


@domain.aggregate
class Order:
    status = String()


def handle(order_id):
    with UnitOfWork():
        order = domain.repository_for(Order).get(order_id)
        httpx.post("https://hook", json={"id": order_id})
        with UnitOfWork():
            domain.repository_for(Order).add(order)

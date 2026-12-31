import httpx

from protean import Aggregate, Domain, UnitOfWork

domain = Domain(name="Scan")


class Order(Aggregate, domain=domain):
    status: str | None = None


def handle(order_id):
    with UnitOfWork():
        order = domain.repository_for(Order).get(order_id)
        httpx.post("https://hook", json={"id": order_id})
        with UnitOfWork():
            domain.repository_for(Order).add(order)

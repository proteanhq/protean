"""Fixture: a child entity whose file does not name the parent."""

from protean import Entity


class OrderItem(Entity):
    sku: str

    def show(self) -> None:
        reveal_type(self.order_id)
        reveal_type(self.order)


OrderItem(sku="s", order_id="o1")

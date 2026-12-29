from protean import Event


class OrderShipped(Event):
    order_id: str | None = None

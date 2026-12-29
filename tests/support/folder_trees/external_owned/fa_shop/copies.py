from protean import Event


class OrderShipped(Event, part_of="Order"):
    order_id: str | None = None

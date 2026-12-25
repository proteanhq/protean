from protean import Aggregate
from protean.fields import field


class Layout(Aggregate):
    # Before the field.
    name: str = field(max_length=50)  # After the field.
    # Between two fields.
    order_id: str | None = None

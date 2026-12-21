from protean import Aggregate
from protean.fields import Identifier, field


class Layout(Aggregate):
    # Before the field.
    name: str = field(max_length=50)  # After the field.
    # Between two fields.
    order_id = Identifier()

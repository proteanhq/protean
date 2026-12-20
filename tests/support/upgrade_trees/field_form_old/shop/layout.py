from protean.fields import Identifier, String
from shop.domain import shop


@shop.aggregate
class Layout:
    # Before the field.
    name = String(max_length=50, required=True)  # After the field.
    # Between two fields.
    order_id = Identifier()

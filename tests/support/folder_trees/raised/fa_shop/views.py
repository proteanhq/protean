from fa_shop.order import Order
from protean import Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import auto

try:

    class OrderView(Projection):
        order_id: str = auto(identifier=True)
        order: Order

except IncorrectUsageError as exc:
    # The kept exception holds the half-built class through its traceback.
    saved = exc
    error = exc.args[0]

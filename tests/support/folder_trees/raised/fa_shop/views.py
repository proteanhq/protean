from protean import Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, Reference

try:

    class OrderView(Projection):
        order_id = Identifier(identifier=True)
        order = Reference("Order")

except IncorrectUsageError as exc:
    # The kept exception holds the half-built class through its traceback.
    saved = exc
    error = exc.args[0]

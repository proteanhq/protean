from protean import Domain
from protean.fields import String

domain = Domain(name="Store")


@domain.aggregate
class Order:
    customer_name = String(max_length=100, required=True)

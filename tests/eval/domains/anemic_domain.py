from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Store")


class Order(Aggregate):
    customer_name = String(max_length=100, required=True)

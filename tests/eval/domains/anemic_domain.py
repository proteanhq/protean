from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Store")


class Order(Aggregate):
    customer_name: str = field(max_length=100)

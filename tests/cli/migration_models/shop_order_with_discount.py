from protean import Domain
from protean.fields import Integer, String

domain = Domain(name="Shop")


@domain.aggregate(database="shop")
class Order:
    name = String(max_length=50)
    discount = Integer()

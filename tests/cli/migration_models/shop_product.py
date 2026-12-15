from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Shop")


class Product(Aggregate, database="shop"):
    name = String(max_length=50)

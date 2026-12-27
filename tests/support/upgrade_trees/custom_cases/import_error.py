from protean import Aggregate
from protean.fields import Custom

raise RuntimeError("never imported")


class Product(Aggregate):
    count = Custom(int, required=True)

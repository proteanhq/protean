from vendor import Aggregate

from protean.fields import Auto


class Order(Aggregate):
    key = Auto(identifier=True)

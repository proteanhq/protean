from shop.orders import *

from protean import Domain

domain = Domain()

domain.aggregate(Order)


class Order:
    pass

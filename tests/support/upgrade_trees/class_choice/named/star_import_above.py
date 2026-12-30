from orders import *

from protean import Domain

domain = Domain()


class Order:
    named = True


domain.aggregate(Order)

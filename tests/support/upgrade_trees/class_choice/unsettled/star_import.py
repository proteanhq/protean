from protean import Domain

domain = Domain()


class Order:
    pass


from orders import *

domain.aggregate(Order)

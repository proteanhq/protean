from protean import Domain

domain = Domain()


class Order:
    pass


try:
    domain.init()
except ValueError as Order:
    print(Order)

domain.aggregate(Order)

from protean import Domain

domain = Domain()


class Other:
    pass


class Order:
    pass


domain.aggregate(Order, stream_category=(Order := Other).__name__)

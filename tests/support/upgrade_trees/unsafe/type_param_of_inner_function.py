def check_order[T](test_domain):
    class Order:
        named = True

    def register[T]():
        test_domain.aggregate(Order, stream_category=str(T))

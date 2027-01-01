def check_order[T](test_domain, T):
    class Order:
        named = True

    class Holder:
        test_domain.aggregate(Order, stream_category=str(T))

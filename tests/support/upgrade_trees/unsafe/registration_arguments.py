from protean import Aggregate, Event


def test_orders(test_domain):
    class Order(Aggregate):
        pass

    class OrderPlaced(Event):
        pass

    class OrderShipped(Event):
        pass

    test_domain.register(Order, internal=True)
    test_domain.register(OrderPlaced, part_of=Order, auto_generated=True)
    test_domain.register(OrderShipped, part_of=Order)

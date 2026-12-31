from protean import Domain

domain = Domain(name="Shop")


@domain.aggregate(provider="default", aggregate_cluster="Order")
class Order:
    pass


@domain.entity(
    part_of=Order, provider="default", database="default", aggregate_cluster="Order"
)
class Item:
    pass


@domain.command(part_of=Order, published=True, aggregate_cluster="Order")
class PlaceOrder:
    pass


@domain.event(part_of=Order, aggregate_cluster="Order")
class OrderPlaced:
    pass


@domain.command_handler(part_of=Order, stream_category="orders")
class OrderCommandHandler:
    pass


@domain.process_manager(stream_categories=["orders"], auto_add_id_field=True)
class Fulfilment:
    pass


@domain.projection(provider="default")
class OrderSummary:
    pass


@domain.subscriber(stream="payments", provider="default")
class PaymentSubscriber:
    pass


@domain.repository(part_of=Order, database="memory")
class OrderRepository:
    pass


@domain.database_model(part_of=Order, database="memory")
class OrderModel:
    pass

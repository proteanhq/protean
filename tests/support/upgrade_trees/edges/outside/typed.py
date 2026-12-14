from pkgdomain import domain


@domain.aggregate(stream_category="typed_orders", schema_name="typed_order_aggregates")
class Order[T]:
    pass

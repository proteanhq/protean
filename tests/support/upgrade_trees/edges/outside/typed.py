from pkgdomain import domain


@domain.aggregate(
    stream_category="typed_orders", suppress_checks=["AGGREGATE_TOO_LARGE"]
)
class Order[T]:
    pass

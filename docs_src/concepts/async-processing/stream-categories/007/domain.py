from protean import Aggregate, Domain

domain = Domain(name="ecommerce")


# --8<-- [start:descriptive]
# Good
class Order(Aggregate, stream_category="customer_order"): ...


# --8<-- [end:descriptive]
DescriptiveOrder = Order


# --8<-- [start:less_clear]
# Less clear
class Order(Aggregate, stream_category="ord"): ...


# --8<-- [end:less_clear]
LessClearOrder = Order

domain.init()

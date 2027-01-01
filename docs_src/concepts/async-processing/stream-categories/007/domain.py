from protean import Aggregate, Domain

domain = Domain(name="ecommerce")


# --8<-- [start:descriptive]
# Good
class Order(Aggregate, stream_category="customer_order"): ...


# --8<-- [end:descriptive]


# --8<-- [start:less_clear]
# Less clear
class Invoice(Aggregate, stream_category="inv"): ...


# --8<-- [end:less_clear]
domain.init()

from protean import Aggregate, Domain, Projection, Projector
from protean.fields import Identifier

domain = Domain(name="ecommerce")


class Order(Aggregate): ...


# --8<-- [start:multi_aggregate]
class Customer(Aggregate): ...


class Product(Aggregate): ...


class SalesDashboard(Projection):
    dashboard_id: Identifier(identifier=True)


class SalesDashboardProjector(
    Projector,
    projector_for=SalesDashboard,
    stream_categories=[
        Order.meta_.stream_category,  # "<domain>::order"
        Customer.meta_.stream_category,  # "<domain>::customer"
        Product.meta_.stream_category,  # "<domain>::product"
    ],
):
    """Builds comprehensive sales view from multiple sources."""


# --8<-- [end:multi_aggregate]

domain.init()

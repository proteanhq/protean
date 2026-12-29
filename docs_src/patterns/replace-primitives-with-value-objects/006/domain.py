from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="PrimitiveCustomer")


# --8<-- [start:customer]
class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str
    shipping_street: str | None = None
    shipping_city: str | None = None
    shipping_state: str | None = None
    shipping_postal_code: str | None = None
    shipping_country: str | None = None
    billing_street: str | None = None
    billing_city: str | None = None
    billing_state: str | None = None
    billing_postal_code: str | None = None
    billing_country: str | None = None


# --8<-- [end:customer]

domain.init()

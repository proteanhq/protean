# --8<-- [start:domain]
# my_app/identity/__init__.py
from protean import Domain

identity_domain = Domain(name="Identity")
# --8<-- [end:domain]


# --8<-- [start:correlation]
from protean import Aggregate
from protean.fields import auto


# Identity context: the authority for customer data
class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str
    email: str


# --8<-- [end:correlation]

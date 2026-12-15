# --8<-- [start:domain]
# my_app/identity/__init__.py
from protean import Domain

identity_domain = Domain(name="Identity")
# --8<-- [end:domain]


# --8<-- [start:correlation]
from protean import Aggregate
from protean.fields import Auto, String


# Identity context: the authority for customer data
class Customer(Aggregate):
    customer_id = Auto(identifier=True)
    name = String(required=True)
    email = String(required=True)


# --8<-- [end:correlation]

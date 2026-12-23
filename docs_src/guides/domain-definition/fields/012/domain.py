from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Accounts")


# --8<-- [start:aggregate]
class Customer(Aggregate):
    email: String(required=True, max_length=254)
    phone: String(max_length=20)
    fax: String(max_length=20, deprecated={"since": "2.1", "removal": "2.3"})


# --8<-- [end:aggregate]

domain.init()

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Users", config={})


# --8<-- [start:aggregate]
class User(Aggregate, database="sqlite"):  # (1)
    name: String(max_length=50)
    email: String(max_length=254)


# --8<-- [end:aggregate]

domain.init()

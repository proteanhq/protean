from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="PrimitiveUser")


# --8<-- [start:user]
class User(Aggregate):
    user_id: str = auto(identifier=True)
    name: str
    email: str
    phone: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    balance_amount: float = 0.0
    balance_currency: str = "USD"


# --8<-- [end:user]

domain.init()

# --8<-- [start:aggregate]
from typing import Annotated

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")

type Email = Annotated[str, field(max_length=254)]


class Customer(Aggregate):
    email: Email
    billing_email: Email | None = None


class Supplier(Aggregate):
    contact_email: Email = field(unique=True)


# --8<-- [end:aggregate]

domain.init()

# --8<-- [start:full]
from typing import Annotated

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def is_company_address(value: str) -> None:
    if not value.endswith("@acme.com"):
        raise ValueError("Use an acme.com address")


type OrderId = Annotated[str, field(max_length=12)]
type Email = Annotated[str, field(max_length=254)]
type WorkEmail = Annotated[Email, field(validators=[is_company_address])]


class Order(Aggregate):
    order_id: OrderId = field(identifier=True)
    buyer_email: Email
    approver_email: WorkEmail | None = None
    cc: list[Email] = field(default_factory=list)


# --8<-- [end:full]

domain.init()

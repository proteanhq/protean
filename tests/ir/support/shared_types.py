"""Shared types, and helpers that build the IR of a domain that uses them."""

from collections.abc import Callable
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any

from protean import Aggregate, Domain, ValueObject
from protean.fields import field


class Address(ValueObject):
    city: str = field(max_length=50)


class OrderStatus(Enum):
    OPEN = "open"
    CLOSED = "closed"


def is_company_domain(value: str) -> None:
    if not value.endswith("@example.com"):
        raise ValueError("Use a company address")


def has_no_spaces(value: str) -> None:
    if " " in value:
        raise ValueError("Remove the spaces")


type OrderId = Annotated[str, field(max_length=8)]
type CustomerId = Annotated[str, field(max_length=36)]
type BareId = str
type WorkOrderId = Annotated[BareId, field(max_length=36)]
type Email = Annotated[str, field(max_length=254, description="Contact address")]
type CheckedEmail = Annotated[
    str,
    field(
        max_length=254,
        validators=[has_no_spaces],
        error_messages={"max_length": "Too long", "required": "Missing"},
    ),
]
type WorkEmail = Annotated[CheckedEmail, field(validators=[is_company_domain])]
type MaybeText = str | None
type Tags = list[str]
type Emails = list[Email]
type Status = OrderStatus
type OpenStatus = Annotated[Status, field(choices=[OrderStatus.OPEN])]
type OpenStatusAlias = OpenStatus
type DescribedOpenStatus = Annotated[OpenStatusAlias, field(description="Open")]
type ShipTo = Address
type Stops = list[Address]
type ShortStops = Annotated[Stops, field(max_length=3)]
type Amount = Decimal
type Price = Annotated[Decimal, field(min_value=Decimal("0.01"))]
type Payload = bytes
type Quantity = Annotated[int, field(min_value=1)]
type Code = Annotated[str, field(max_length=20)]

type Nickname = Annotated[str, field(min_length=3)]
type AddressSet = set[Address]
type AddressMap = dict[str, Address]
type Slug = Annotated[str, field(pattern=r"[a-z]+", sanitize=True)]
type Rate = Annotated[Decimal, field(precision=5, scale=2, max_value=Decimal("1.5"))]
type MaybeTexts = list[str | None]
type Statuses = list[OrderStatus]
type RushOrderId = Annotated[WorkOrderId, field(description="Rush")]
type RushOrderIds = list[RushOrderId]

# A quoted type inside a ``type`` statement resolves when the domain initializes.
type QuotedAddress = "Address"
type QuotedMaybeAddress = "Address | None"
type QuotedCount = "int"
type QuotedStatus = "OrderStatus"
type QuotedStops = list["Address"]
type QuotedAddressSet = set["Address"]
type QuotedAddressMap = dict[str, "Address"]
type QuotedCounts = list["int"]
type QuotedCountMap = dict["str", "int"]
type QuotedMaybeCounts = list["int | None"]
type ShortQuotedStops = Annotated[QuotedStops, field(max_length=3)]
type QuotedItemStops = list[QuotedAddress]
type QuotedWholeList = "list[Address]"

# A plain assignment alias has no name of its own.
PlainId = str


def fqn(alias: Any) -> str:
    return f"{alias.__module__}.{alias.__name__}"


def build_ir(*elements: tuple[type, dict[str, Any]] | type) -> dict[str, Any]:
    """Return the IR of a domain that holds ``elements``, each a class or a class with its options."""
    domain = Domain(name="Shop")
    try:
        for element in elements:
            cls, options = element if isinstance(element, tuple) else (element, {})
            domain.register(cls, **options)
        domain.init(traverse=False)
        return domain.to_ir()
    finally:
        # A class belongs to one open domain, and tests share ``Address``.
        domain.close()


def order_ir(annotation: Any, declare: Callable[[], Any] | None = None) -> dict:
    """Return the IR of an ``Order`` with one field ``value``, and ``declare()`` as its declaration."""
    if declare is None:

        class Order(Aggregate):
            value: annotation  # type: ignore[valid-type]

    else:

        class Order(Aggregate):  # type: ignore[no-redef]
            value: annotation = declare()  # type: ignore[valid-type]

    return build_ir(Address, Order)


def value_field(ir: dict) -> dict:
    """Return the entry of the field ``value`` of the aggregate that ``order_ir`` builds."""
    (cluster,) = ir["clusters"].values()
    return cluster["aggregate"]["fields"]["value"]

# --8<-- [start:full]
from protean import Aggregate, Domain

domain = Domain()


# --8<-- [start:type]
from dataclasses import dataclass


@dataclass(frozen=True)
class CouponCode:
    campaign: str
    percent: int


def parse_coupon(value: object) -> CouponCode:
    campaign, _, percent = str(value).partition("-")
    if not percent.isdigit():
        raise ValueError(f"{value!r} is not a coupon code such as 'SPRING-10'")
    return CouponCode(campaign, int(percent))


def format_coupon(coupon: CouponCode) -> str:
    return f"{coupon.campaign}-{coupon.percent}"


# --8<-- [end:type]


# --8<-- [start:field]
from protean.fields import field


class Order(Aggregate):
    coupon: CouponCode | None = field(
        default=None, converter=parse_coupon, serializer=format_coupon
    )


# --8<-- [end:field]


# --8<-- [start:shared]
from typing import Annotated

type Coupon = Annotated[
    CouponCode, field(converter=parse_coupon, serializer=format_coupon)
]


class Customer(Aggregate):
    welcome_coupon: Coupon
    unused_coupons: list[Coupon] = field(default_factory=list)


# --8<-- [end:shared]
# --8<-- [end:full]

domain.register(Order)
domain.register(Customer)
domain.init(traverse=False)

from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Coupons")


class CouponCode(ValueObject):
    code: str


def to_coupon(value: str) -> CouponCode:
    return CouponCode(code=value)


def dump_coupon(value: CouponCode) -> str:
    return value.code


class Order(Aggregate):
    coupon: CouponCode | None = field(
        default=None, converter=to_coupon, serializer=dump_coupon
    )


Order(coupon="X")  # type: ignore[arg-type]
Order(coupon=CouponCode(code="X"))  # pyright: ignore[reportArgumentType]

"""A plain class outside the legal field types, with its converter and serializers.

The postponed annotations make each serializer's return annotation a string.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CouponCode:
    code: str

    @property
    def number(self) -> int:
        return int("".join(filter(str.isdigit, self.code)))


def make_coupon(value: Any, prefix: str = "") -> CouponCode:
    if value != str(value).upper():
        raise ValueError("coupon codes are upper case")
    return CouponCode(f"{prefix}{value}")


def make_coupon_from_number(value: Any) -> CouponCode:
    return CouponCode(f"SAVE{value}")


def dump_coupon(coupon: CouponCode) -> str:
    return coupon.code


def dump_coupon_number(coupon: CouponCode) -> int:
    return coupon.number


class CouponDumper:
    def __call__(self, coupon: CouponCode) -> str:
        return coupon.code

"""Fixture: a ``choices`` list written in ``field()`` gives the field a ``Literal`` type."""

from typing import Any

from protean import Aggregate
from protean.fields import field

SIZES = ["S", "M", "L"]
SIZE_M = "M"


class Shirt(Aggregate):
    size: str = field(choices=["S", "M", "L"])


class Rating(Aggregate):
    stars: int = field(choices=[1, 2, 3], default=1)
    final: bool = field(choices=[True], default=True)


class Optional(Aggregate):
    size: str | None = field(choices=["S", "M"], default=None)


class NamedList(Aggregate):
    size: str = field(choices=SIZES)


class NamedItem(Aggregate):
    size: str = field(choices=["S", SIZE_M])


class Level(Aggregate):
    height: int = field(choices=[-1, 0, 1], default=0)


class Untyped(Aggregate):
    size: Any = field(choices=["S", "M"])


class TwoTypes(Aggregate):
    size: int | str = field(choices=["S", "M"])


class Uniform(Shirt):
    size: str = field(choices=["S", "M"])


def use(shirt: Shirt, rating: Rating, optional: Optional) -> None:
    reveal_type(shirt.size)  # R: Literal['S'] | Literal['M'] | Literal['L']
    Shirt(size="M")
    Shirt(size="XL")  # P: arg-type
    shirt.size = "S"
    shirt.size = "XL"  # P: assignment

    reveal_type(rating.stars)  # R: Literal[1] | Literal[2] | Literal[3]
    reveal_type(rating.final)  # R: Literal[True]
    Rating(stars=3)
    Rating(stars=4)  # P: arg-type

    reveal_type(optional.size)  # R: Literal['S'] | Literal['M'] | None
    optional.size = None
    optional.size = "L"  # P: assignment


def negative_number(level: Level) -> None:
    reveal_type(level.height)  # R: Literal[-1] | Literal[0] | Literal[1]
    Level(height=-1)
    Level(height=-2)  # P: arg-type


def redeclared(uniform: Uniform) -> None:
    reveal_type(uniform.size)  # R: Literal['S'] | Literal['M']
    Uniform(size="L")  # P: arg-type


def keep_the_annotation(named_list: NamedList, named_item: NamedItem) -> None:
    reveal_type(named_list.size)  # R: str
    NamedList(size="XL")
    reveal_type(named_item.size)  # R: str
    NamedItem(size="XL")


def keep_any_and_a_union(untyped: Untyped, two_types: TwoTypes) -> None:
    reveal_type(untyped.size)  # R: Any
    Untyped(size=3)
    reveal_type(two_types.size)  # R: int | str
    TwoTypes(size="L")

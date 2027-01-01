"""Fixture: a ``choices`` list written in ``field()`` gives the field a ``Literal`` type."""

from typing import Annotated, Any

from protean import Aggregate
from protean.fields import field

SIZES = ["S", "M", "L"]
SIZE_M = "M"

type Size = Annotated[str, field(choices=["S", "M", "L"])]
type SizeCode = str
type ColourCode = str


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


class WrongValues(Aggregate):
    size: str = field(choices=[1, 2])  # E: assignment


class Ratio(Aggregate):
    value: float = field(choices=[1, 2], default=1)


class NoValues(Aggregate):
    size: str = field(choices=[], default="M")


class Jacket(Aggregate):
    size: Size


class Label(Aggregate):
    size: SizeCode = field(choices=["S", "M"])
    named: SizeCode = field(choices=SIZES)
    colour: ColourCode


# The constructor argument follows the other arguments of ``field()``.
class Arguments(Aggregate):
    required: str = field(choices=["S", "M"])
    factory: str = field(choices=["S", "M"], default_factory=str)
    hidden: str = field(choices=["S", "M"], default="S", init=False)
    shown: str = field(choices=["S", "M"], default="S", init=True)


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


def use_arguments(arguments: Arguments) -> None:
    Arguments(required="S")
    Arguments(required="S", shown="M")
    Arguments()  # E: call-arg
    Arguments(required="S", hidden="S")  # E: call-arg
    reveal_type(arguments.hidden)  # R: Literal['S'] | Literal['M']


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


def keep_the_annotation_of_other_lists(ratio: Ratio, no_values: NoValues) -> None:
    reveal_type(ratio.value)  # R: float
    reveal_type(no_values.size)  # R: str


def list_in_a_shared_type(jacket: Jacket) -> None:
    Jacket(size="XL")
    jacket.size = "XL"


def choices_replace_a_shared_type(label: Label) -> None:
    reveal_type(label.size)  # R: Literal['S'] | Literal['M']
    label.size = "XL"  # P: assignment
    label.colour = label.size
    Label(size="S", named="S", colour=label.size)
    label.colour = label.named  # P: assignment


def keep_any_and_a_union(untyped: Untyped, two_types: TwoTypes) -> None:
    reveal_type(untyped.size)  # R: Any
    Untyped(size=3)
    reveal_type(two_types.size)  # R: int | str
    TwoTypes(size="L")

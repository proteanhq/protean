"""Fixture: the ``type`` statements that name no single class keep mypy's own type."""

import enum
from collections.abc import Callable
from typing import NamedTuple, Protocol, TypedDict

from protean import Aggregate

type Code = str | int
type Scores = dict[str, int]
type Pair = tuple[int, str]
type Shout = Callable[[str], str]
type Bag[T] = list[T]


class Color(enum.Enum):
    RED = "red"


type Paint = Color


class Size(TypedDict):
    width: int


class Point(NamedTuple):
    x: int


type Measure = Size
type Place = Point


class Named(Protocol):
    name: str


class Label:
    name: str = ""


type Anything = object
type WithName = Named
type Flag = bool
type CustomerId = str
type BuyerId = CustomerId


class Item(Aggregate):
    code: Code
    scores: Scores
    pair: Pair
    bag: Bag[int]
    paint: Paint
    measure: Measure
    place: Place


class Holder:
    type Inner = str

    inner: Inner = "a"


def read(item: Item, shout: Shout) -> None:
    reveal_type(item.code)  # R: str | int
    reveal_type(item.scores)  # R: dict[str, int]
    reveal_type(item.pair)  # R: tuple[int, str]
    reveal_type(item.bag)  # R: list[int]
    reveal_type(item.paint)  # R: Color
    reveal_type(item.measure)  # R: TypedDict(Size, {'width': int})
    reveal_type(item.place)  # R: tuple[int, fallback=Point]
    reveal_type(shout)  # R: def (str) -> str
    item.code = 3
    item.paint = Color.RED


def read_more(anything: Anything, named: WithName, flag: Flag) -> int:
    reveal_type(anything)  # R: object
    reveal_type(named)  # R: Named
    reveal_type(Holder().inner)  # R: str
    match flag:
        case True:
            return 1
        case False:
            return 2


# A value of the base type passes for each of these.
read_more(3, Label(), True)


# An alias of a shared type is another name for it.
def same_type(customer_id: CustomerId, buyer_id: BuyerId) -> None:
    buyer: BuyerId = customer_id
    customer: CustomerId = buyer_id
    print(buyer, customer)


Item(
    code=1,
    scores={"a": 1},
    pair=(1, "a"),
    bag=[1],
    paint=Color.RED,
    measure={"width": 1},
    place=Point(1),
)

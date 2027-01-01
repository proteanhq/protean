"""Fixture: the ``type`` statements that name no single class keep mypy's own type."""

import enum
from collections.abc import Callable

from protean import Aggregate

type Code = str | int
type Scores = dict[str, int]
type Pair = tuple[int, str]
type Shout = Callable[[str], str]
type Bag[T] = list[T]


class Color(enum.Enum):
    RED = "red"


type Paint = Color


class Item(Aggregate):
    code: Code
    scores: Scores
    pair: Pair
    bag: Bag[int]
    paint: Paint


def read(item: Item, shout: Shout) -> None:
    reveal_type(item.code)  # R: str | int
    reveal_type(item.scores)  # R: dict[str, int]
    reveal_type(item.pair)  # R: tuple[int, str]
    reveal_type(item.bag)  # R: list[int]
    reveal_type(item.paint)  # R: Color
    reveal_type(shout)  # R: def (str) -> str
    item.code = 3
    item.paint = Color.RED


Item(code=1, scores={"a": 1}, pair=(1, "a"), bag=[1], paint=Color.RED)

"""Plain mixins whose quoted ``field()`` annotations name types of this module."""

from enum import Enum

from protean.fields import field


class RatedMixin:
    rating: "Rating | None" = field(default=None)
    scores: "list[Score]" = field(default_factory=list)
    past: list["Score"] = field(default_factory=list)


class MisspeltMixin:
    rating: "Raiting" = field()  # noqa: F821


class Rating(Enum):
    GOOD = "good"


Score = int

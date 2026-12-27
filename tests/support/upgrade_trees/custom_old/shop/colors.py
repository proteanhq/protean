from enum import Enum


class Color:
    """A brand color, with a stored form that differs from the serializer's output."""

    def __init__(self, hex: str) -> None:
        self.hex = hex

    def to_dict(self) -> dict[str, str]:
        return {"hex": self.hex}


def parse_color(value: object) -> Color:
    return value if isinstance(value, Color) else Color(str(value))


def dump_color(color: Color) -> str:
    return color.hex


class Labelled(Enum):
    pass


class Size(Labelled):
    SMALL = "small"
    LARGE = "large"

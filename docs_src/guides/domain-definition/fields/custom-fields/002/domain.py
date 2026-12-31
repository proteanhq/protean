import re

from protean import Domain

domain = Domain(name="Palettes")


class Color:
    """An RGB color stored as a ``#RRGGBB`` hex string."""

    __slots__ = ("hex",)

    def __init__(self, value: str) -> None:
        normalized = str(value).upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", normalized):
            raise ValueError(f"{value!r} is not a '#RRGGBB' hex color")
        self.hex = normalized

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Color) and other.hex == self.hex

    def __hash__(self) -> int:
        return hash(self.hex)

    def __repr__(self) -> str:
        return f"Color({self.hex!r})"


def parse_color(value: object) -> Color:
    """Parse a raw value into a Color, accepting an existing Color unchanged."""
    if isinstance(value, Color):
        return value
    return Color(value)  # type: ignore[arg-type]


def color_to_hex(color: Color) -> str:
    return color.hex


# --8<-- [start:conformance]
from protean.fields import field
from protean.integrations.pytest.custom_field_conformance import (
    run_custom_field_conformance,
)


def test_color_field_conformance():
    run_custom_field_conformance(
        Color,
        field(converter=parse_color, serializer=color_to_hex),
        valid_input="#3366ff",
        expected=Color("#3366FF"),
        invalid_input="not-a-color",
    )


# --8<-- [end:conformance]

domain.init()

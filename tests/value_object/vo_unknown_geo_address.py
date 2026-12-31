"""An ``Address`` value object that names an unknown class, and an ``Outer`` that embeds it by name."""

from protean import ValueObject


class Address(ValueObject):
    city: str | None = None
    geo: "Unknown | None" = None  # noqa: F821


class Outer(ValueObject):
    address: "Address | None" = None

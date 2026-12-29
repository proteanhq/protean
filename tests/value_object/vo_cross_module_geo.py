"""The ``Geo`` value object that ``vo_cross_module_address`` names by a string."""

from protean import ValueObject


class Geo(ValueObject):
    lat: str | None = None

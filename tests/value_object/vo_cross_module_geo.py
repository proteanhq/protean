"""The ``Geo`` value object that ``vo_cross_module_address`` names by a string."""

from protean import ValueObject
from protean.fields import String


class Geo(ValueObject):
    lat = String()

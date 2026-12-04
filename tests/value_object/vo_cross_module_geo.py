"""The ``Geo`` value object that ``vo_cross_module_address`` names by a string."""

from protean.core.value_object import BaseValueObject
from protean.fields import String


class Geo(BaseValueObject):
    lat = String()

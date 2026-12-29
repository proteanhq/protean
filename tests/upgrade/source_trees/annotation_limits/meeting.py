from protean.core.value_object import BaseValueObject
from protean.fields import DateTime

from .moments import Moments


class Meeting(BaseValueObject):
    at = DateTime(choices=Moments)

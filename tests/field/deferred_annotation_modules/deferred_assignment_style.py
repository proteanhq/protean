from __future__ import annotations

from protean.core.value_object import BaseValueObject
from protean.fields import String


class DeferredVO(BaseValueObject):
    name = String(max_length=50, required=True)

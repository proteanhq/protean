from __future__ import annotations

from protean import ValueObject
from protean.fields import String


class DeferredVO(ValueObject):
    name = String(max_length=50, required=True)

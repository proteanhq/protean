from __future__ import annotations

from protean import ValueObject
from protean.fields import field


class DeferredVO(ValueObject):
    name: str = field(max_length=50)

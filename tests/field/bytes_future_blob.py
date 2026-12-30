"""An aggregate in a module with postponed annotations, for the base64 reader tests."""

from __future__ import annotations

from protean import Aggregate
from protean.fields import field


class FutureBlob(Aggregate):
    data: bytes


class LateBlob(Aggregate):
    shared: SharedBytes | None = None
    items: list[SharedBytes] = field(default_factory=list)
    plain: PlainBytes | None = None


type SharedBytes = bytes
PlainBytes = bytes

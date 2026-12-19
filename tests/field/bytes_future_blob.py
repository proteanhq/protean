"""An aggregate in a module with postponed annotations, for the base64 reader tests."""

from __future__ import annotations

from protean import Aggregate


class FutureBlob(Aggregate):
    data: bytes

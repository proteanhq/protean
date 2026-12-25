"""An aggregate whose annotations are strings, because its module postpones them."""

from __future__ import annotations

from datetime import time

from protean import Aggregate


class FutureSlot(Aggregate):
    opens: time
    breaks: list[time | None] | None = None

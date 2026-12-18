"""A free-form JSON field declared under ``from __future__ import annotations``."""

from __future__ import annotations

from typing import Any

from protean import Aggregate


class Receipt(Aggregate):
    meta: dict[str, Any]

"""A free-form JSON field declared under ``from __future__ import annotations``."""

from __future__ import annotations

from typing import Any

from protean import Aggregate, Entity
from protean.fields import field


class Receipt(Aggregate):
    meta: dict[str, Any]


class DeferredMixin:
    meta: dict[str, Any] | None = None


class DeferredItem(Entity, part_of=Receipt):
    meta: dict[str, Any] = field(default_factory=dict)

"""Elements whose annotations use names that the module imports below the classes."""

from __future__ import annotations

from protean import Aggregate, ValueObject


class LateMixin:
    checked: Later | None = None


class LateWindow(ValueObject):
    opens: Later
    breaks: list[Later] | None = None


class LateSlot(LateMixin, Aggregate, fact_events=True):
    opens: Later
    breaks: list[Later] | None = None
    named: dict[str, Later | None] | None = None
    aliased: LateAlias | None = None
    window: LateWindow | None = None


class LateChildSlot(LateSlot):
    label: str = "child"


from datetime import time as Later

type LateAlias = Later

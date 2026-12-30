"""Elements whose annotations use a ``timedelta`` name that the module imports below the classes."""

from __future__ import annotations

from protean import Aggregate


class LateShift(Aggregate, fact_events=True):
    offset: LateDuration
    breaks: list[LateDuration] | None = None
    named: dict[str, LateDuration | None] | None = None
    aliased: LateAlias | None = None


class LateChildShift(LateShift):
    label: str = "child"


from datetime import timedelta as LateDuration

type LateAlias = LateDuration

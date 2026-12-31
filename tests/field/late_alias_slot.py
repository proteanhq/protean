"""Elements with a ``List`` of a ``type`` statement whose value names something the module binds below the classes."""

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.fields import Identifier, List

type Clock = Later
type Break = Clock
type Note = LateText


class AliasWindow(ValueObject):
    breaks = List(content_type=Clock)


class AliasSlot(Aggregate, fact_events=True):
    breaks = List(content_type=Clock, max_length=2, description="Break times")
    nested = List(content_type=List(content_type=Break))
    notes = List(content_type=Note)
    window: AliasWindow | None = None


class AliasChildSlot(AliasSlot):
    label: str = "child"


class DefaultBreaks:
    breaks = ["10:00:00"]


class AliasDefaultSlot(DefaultBreaks, AliasSlot):
    pass


class AliasShift(Entity, part_of=AliasSlot):
    breaks = List(content_type=Clock)


class PlanBreaks(Command, part_of=AliasSlot):
    breaks = List(content_type=Clock)


class BreaksPlanned(Event, part_of=AliasSlot):
    breaks = List(content_type=Clock)


class BreakBoard(Projection):
    slot_id = Identifier(identifier=True)
    breaks = List(content_type=Clock)


from datetime import time as Later

LateText = str

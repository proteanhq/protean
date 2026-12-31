"""Elements with a list of a ``type`` statement whose value names something the module binds below the classes."""

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.fields import auto
from tests.field.list_specs import list_spec

type Clock = Later
type Break = Clock
type Note = LateText


class AliasWindow(ValueObject):
    breaks = list_spec(Clock)


class AliasSlot(Aggregate, fact_events=True):
    breaks = list_spec(Clock, max_length=2, description="Break times")
    nested = list_spec(list_spec(Break))
    notes = list_spec(Note)
    window: AliasWindow | None = None


class AliasChildSlot(AliasSlot):
    label: str = "child"


class DefaultBreaks:
    breaks = ["10:00:00"]


class AliasDefaultSlot(DefaultBreaks, AliasSlot):
    pass


class AliasShift(Entity, part_of=AliasSlot):
    breaks = list_spec(Clock)


class PlanBreaks(Command, part_of=AliasSlot):
    breaks = list_spec(Clock)


class BreaksPlanned(Event, part_of=AliasSlot):
    breaks = list_spec(Clock)


class BreakBoard(Projection):
    slot_id: str = auto(identifier=True)
    breaks = list_spec(Clock)


from datetime import time as Later

LateText = str

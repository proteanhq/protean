from datetime import datetime
from enum import Enum

from vendor import make_key

from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    Index,
    ProcessManager,
)
from protean.fields import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Decimal,
    Float,
    Identifier,
    Integer,
    String,
)

domain = Domain(name="Refused")


class Size(Enum):
    SMALL = "small"


def make_number():
    return 7


class UniqueRef(Aggregate):
    ref = Auto(unique=True)
    bounded = Auto(unique=True, max_length=40)


class IndexedRef(Aggregate, indexes=[Index("ref")]):
    ref = Auto()
    other = Auto()


class UniqueRefCommand(Command):
    ref = Auto(unique=True)


class Listed(Aggregate):
    key = Auto(identifier=True, choices=["a", "b"])


class ListedBounded(Aggregate):
    key = Auto(identifier=True, choices=["a", "b"], max_length=3)


class ListedCommand(Command):
    key = Auto(identifier=True, choices=["a", "b"])


class Incremented(Aggregate):
    key = Auto(identifier=True, increment=True)


class DateTimeKey(Aggregate):
    key = DateTime(identifier=True)


class CreatedKey(Aggregate):
    key = DateTime(identifier=True, auto_now_add=True)


class DateKey(Aggregate):
    key = Date(identifier=True)


class FloatKey(Aggregate):
    key = Float(identifier=True)


class DecimalKey(Aggregate):
    key = Decimal(identifier=True)


class BooleanKey(Command):
    key = Boolean(identifier=True)


class EnumText(Aggregate):
    key = String(identifier=True, max_length=20, choices=Size)


class Numbered(Aggregate):
    key = Auto(identifier=True, min_value=1)


class NoneLimit(Aggregate):
    key = Auto(identifier=True, max_length=None, min_value=None)


class Precise(Aggregate):
    key = Auto(identifier=True, precision=3)


class Surrogate(Aggregate):
    ref = Auto(min_value=1)


class Times(Aggregate):
    long_at = DateTime(auto_now=True, max_length=30)
    least_at = DateTime(auto_now_add=True, min_value=1)
    clean_at = DateTime(auto_now=True, sanitize=False)
    none_at = DateTime(auto_now=True, max_length=None)
    changed_at = DateTime(auto_now=True, default=datetime.now)


class Sourced(Aggregate, event_sourced=True):
    placed_at = DateTime(auto_now_add=True, default=datetime.now)


class SourcedPlaced(Event, part_of=Sourced):
    placed_at = DateTime(auto_now_add=True)


class Fulfilment(ProcessManager):
    opened_at = DateTime(auto_now_add=True, default=datetime.now)


class SentWithDefault(Command):
    sent_at = DateTime(auto_now_add=True, default=datetime.now)


class HiddenCommand(Command):
    key = Identifier(identifier=True, init=False)


class HiddenAggregate(Aggregate):
    key = Identifier(identifier=True, init=False)


class HiddenText(Aggregate):
    key = String(identifier=True, max_length=20, init=False)


class HiddenNumber(Aggregate):
    key = Integer(identifier=True, init=False, default=make_number)


class OpenCommand(Command):
    key = Identifier(identifier=True, init=True)


class UnsortedText(Aggregate):
    key = String(identifier=True, max_length=20, default=make_key)


class OtherSurrogate(Aggregate):
    typed = Auto(identity_type="uuid")
    planned = Auto(identity_strategy="function")


class References(Aggregate):
    optional = Identifier()
    not_required = Identifier(required=False)
    needed = Identifier(required=True)
    defaulted = Identifier(default="7")

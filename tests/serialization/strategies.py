"""Domain models, Hypothesis strategies and assertions for the serialization round-trip suite.

The suite checks that ``to_dict()`` (``S``) and reconstruction through
``Type.from_dict(data)`` (``D``) are inverses. Each element kind defines equality
differently, so each asserts a different invariant:

* **Value objects** compare the field values in ``__eq__``, so the strongest form
  holds directly::

      D(S(x)) == x

* **Entities and aggregates** compare the surrogate id in ``__eq__``. Object
  equality alone would ignore every non-identity field. The suite asserts
  **serializer idempotence** on the full dict, which checks every field::

      S(D(S(x))) == S(x)

* **Events and commands** also use identity equality. Reconstruction
  rebuilds volatile ``_metadata`` (fresh timestamps/versions). The suite
  asserts **payload idempotence** (idempotence with ``_metadata`` excluded)
  plus object equality.

The models cover the serializable field types in ``protean.fields.__all__``, with
the exceptions below. ``Auto`` is the generated surrogate identity of the entity
and aggregate models. The idempotence tests check its ``id`` value in
``to_dict()``. The
models leave out ``Reference`` (navigation, not data) and ``ValueObjectList``.
``ValueObjectList`` is a legacy
raw ``Field`` that pydantic-based elements reject. It predates the ``FieldSpec``
serialization path these tests cover.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.domain import Domain
from protean.fields import field
from tests.shared import init_without_logging

serialization_domain = Domain(name="Serialization")

# Building a domain object takes a variable time, so a wall-clock deadline would
# fail at random under parallel CI load. The example cap keeps the suite fast.
roundtrip_settings = settings(
    deadline=None,
    max_examples=100,
    suppress_health_check=[HealthCheck.too_slow],
)


class Priority(Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Money(ValueObject, domain=serialization_domain):
    amount: Decimal | None = None
    currency: str | None = None


class Address(ValueObject, domain=serialization_domain):
    """An address that nests another value object."""

    street: str | None = None
    city: str | None = None
    money: Money | None = None


class StockLevels(ValueObject, domain=serialization_domain):
    """Stock counts that default to zero, for the all-default value object regression test."""

    on_hand: int = 0
    reserved: int = 0


class Scalars(ValueObject, domain=serialization_domain):
    """A value object with a field of each scalar and collection type."""

    a_string: str | None = None
    a_text: str | None = None
    an_int: int | None = None
    a_float: float | None = None
    a_decimal: Decimal | None = None
    a_bool: bool | None = None
    a_date: date | None = None
    a_datetime: datetime | None = None
    an_ident: str | None = None
    a_status: Priority | None = None
    a_str_list: list[str] = field(default_factory=list)
    an_int_list: list[int] = field(default_factory=list)
    a_dict: dict[str, Any] | list[Any] = field(default_factory=dict)


class LineItem(Entity, domain=serialization_domain, part_of="Cart"):
    product: str | None = None
    qty: int | None = None
    price: Decimal | None = None


class Coupon(Entity, domain=serialization_domain, part_of="Cart"):
    code: str | None = None
    percent: int | None = None


class Cart(Aggregate, domain=serialization_domain):
    label: str | None = None
    opened_at: datetime | None = None
    money: Money | None = None
    items: list[LineItem] = field(default_factory=list)
    coupon: Coupon | None = None


class Inventory(Aggregate, domain=serialization_domain):
    """A stock record that embeds the all-default ``StockLevels`` value object."""

    sku: str | None = None
    levels: StockLevels | None = None


class CartOpened(Event, domain=serialization_domain, part_of="Cart"):
    label: str | None = None
    opened_at: datetime | None = None
    money: Money | None = None


class OpenCart(Command, domain=serialization_domain, part_of="Cart"):
    label: str | None = None
    opened_at: datetime | None = None


class Slot(ValueObject, domain=serialization_domain):
    starts: time | None = None


class Schedule(Aggregate, domain=serialization_domain):
    """An aggregate with a field of each type whose JSON form is text or a list."""

    ref: uuid.UUID | None = None
    starts: time | None = None
    wait: timedelta | None = None
    blob: bytes | None = None
    tags: set[str] = field(default_factory=set)
    seen: set[datetime] = field(default_factory=set)
    refs: list[uuid.UUID] = field(default_factory=list)
    times: list[time] = field(default_factory=list)
    waits: list[timedelta] = field(default_factory=list)
    blobs: list[bytes] = field(default_factory=list)
    ref_set: set[uuid.UUID] = field(default_factory=set)
    named_waits: dict[str, timedelta] = field(default_factory=dict)
    slot: Slot | None = None


class Scheduled(Event, domain=serialization_domain, part_of="Schedule"):
    ref: uuid.UUID | None = None
    starts: time | None = None
    wait: timedelta | None = None
    blob: bytes | None = None
    tags: set[str] = field(default_factory=set)
    seen: set[datetime] = field(default_factory=set)


init_without_logging(serialization_domain)


def optional(strategy: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    """Add ``None`` to the strategy, because an unset field must round-trip like a set one."""
    return st.none() | strategy


# ``String`` defaults to ``max_length=255``, so drawn strings stay well under it.
strings = st.text(max_size=64)
# ``Text`` has no length cap.
texts = st.text(max_size=256)
integers = st.integers(min_value=-(10**12), max_value=10**12)
# NaN never equals itself, which breaks equality. ``inf`` is no meaningful stored value.
floats = st.floats(allow_nan=False, allow_infinity=False, width=64)
# Decimals are string-encoded, so any finite decimal round-trips exactly.
decimals = st.decimals(
    allow_nan=False,
    allow_infinity=False,
    min_value=Decimal("-1e15"),
    max_value=Decimal("1e15"),
)
booleans = st.booleans()
dates = st.dates()
# Naive datetimes and several fixed offsets besides UTC send non-UTC offsets
# through the isoformat round-trip. Named ``st.timezones()`` zones would make the
# suite nondeterministic and need ``tzdata``. Fixed offsets still vary the
# serialized offset.
_zones = [
    None,
    UTC,
    timezone(timedelta(hours=5, minutes=30)),
    timezone(timedelta(hours=-8)),
    timezone(timedelta(hours=13)),
]
timezones = st.sampled_from(_zones)
# Local mean time has offsets with seconds. A ``time`` with such an offset does
# not read back, so only ``datetimes`` draws this one.
datetime_timezones = st.sampled_from(
    [*_zones, timezone(timedelta(hours=5, minutes=53, seconds=28))]
)
# A day inside each end of the range keeps every offset above convertible to
# UTC, which field validation does.
datetimes = st.datetimes(
    min_value=datetime.min + timedelta(days=1),
    max_value=datetime.max - timedelta(days=1),
    timezones=datetime_timezones,
)
identifiers = st.uuids().map(str)
uuids = st.uuids()
# Naive only, because a ``time`` field refuses a ``tzinfo``.
times = st.times()
# The full range, negative, zero and microsecond durations included.
durations = st.timedeltas()
# Non-UTF-8 bytes and ``b""`` included.
blobs = st.binary(max_size=32)
statuses = st.sampled_from([p.value for p in Priority])
# A list of text refuses the empty string as an item.
string_lists = st.lists(st.text(min_size=1, max_size=64), max_size=5)
int_lists = st.lists(integers, max_size=5)
dicts = st.dictionaries(strings, st.one_of(integers, strings, booleans), max_size=5)


@st.composite
def money_st(draw: st.DrawFn) -> Money:
    return Money(amount=draw(optional(decimals)), currency=draw(optional(strings)))


@st.composite
def address_st(draw: st.DrawFn) -> Address:
    return Address(
        street=draw(optional(strings)),
        city=draw(optional(strings)),
        money=draw(optional(money_st())),
    )


@st.composite
def scalars_st(draw: st.DrawFn) -> Scalars:
    return Scalars(
        a_string=draw(optional(strings)),
        a_text=draw(optional(texts)),
        an_int=draw(optional(integers)),
        a_float=draw(optional(floats)),
        a_decimal=draw(optional(decimals)),
        a_bool=draw(optional(booleans)),
        a_date=draw(optional(dates)),
        a_datetime=draw(optional(datetimes)),
        an_ident=draw(optional(identifiers)),
        a_status=draw(optional(statuses)),
        # List and Dict fields reject ``None`` and default to empty, so they are
        # drawn directly. An empty list or dict covers the unset case.
        a_str_list=draw(string_lists),
        an_int_list=draw(int_lists),
        a_dict=draw(dicts),
    )


@st.composite
def schedule_st(draw: st.DrawFn) -> Schedule:
    return Schedule(
        ref=draw(optional(uuids)),
        starts=draw(optional(times)),
        wait=draw(optional(durations)),
        blob=draw(optional(blobs)),
        tags=draw(st.sets(st.text(min_size=1, max_size=16), max_size=5)),
        seen=draw(st.sets(datetimes, max_size=3)),
        refs=draw(st.lists(uuids, max_size=3)),
        times=draw(st.lists(times, max_size=3)),
        waits=draw(st.lists(durations, max_size=3)),
        blobs=draw(st.lists(blobs, max_size=3)),
        ref_set=draw(st.sets(uuids, max_size=3)),
        named_waits=draw(st.dictionaries(strings, durations, max_size=3)),
        slot=draw(optional(st.builds(Slot, starts=optional(times)))),
    )


@st.composite
def scheduled_st(draw: st.DrawFn) -> Scheduled:
    return Scheduled(
        ref=draw(optional(uuids)),
        starts=draw(optional(times)),
        wait=draw(optional(durations)),
        blob=draw(optional(blobs)),
        tags=draw(st.sets(st.text(min_size=1, max_size=16), max_size=5)),
        seen=draw(st.sets(datetimes, max_size=3)),
    )


@st.composite
def line_item_st(draw: st.DrawFn) -> LineItem:
    return LineItem(
        product=draw(optional(strings)),
        qty=draw(optional(integers)),
        price=draw(optional(decimals)),
    )


@st.composite
def coupon_st(draw: st.DrawFn) -> Coupon:
    return Coupon(code=draw(optional(strings)), percent=draw(optional(integers)))


@st.composite
def cart_st(draw: st.DrawFn) -> Cart:
    return Cart(
        label=draw(optional(strings)),
        opened_at=draw(optional(datetimes)),
        money=draw(optional(money_st())),
        items=draw(st.lists(line_item_st(), max_size=4)),
        coupon=draw(optional(coupon_st())),
    )


@st.composite
def cart_opened_st(draw: st.DrawFn) -> CartOpened:
    return CartOpened(
        label=draw(optional(strings)),
        opened_at=draw(optional(datetimes)),
        money=draw(optional(money_st())),
    )


@st.composite
def open_cart_st(draw: st.DrawFn) -> OpenCart:
    return OpenCart(
        label=draw(optional(strings)),
        opened_at=draw(optional(datetimes)),
    )


def _payload(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != "_metadata"}


def assert_value_object_roundtrip(vo: Any) -> None:
    serialized = vo.to_dict()
    json.dumps(serialized)
    assert type(vo).from_dict(serialized) == vo


def assert_entity_roundtrip(obj: Any) -> None:
    serialized = obj.to_dict()
    json.dumps(serialized)
    rebuilt = type(obj).from_dict(serialized, rebuild=True)
    assert rebuilt.to_dict() == serialized
    # Equality on entities compares the id, so this checks that the id survives.
    assert rebuilt == obj


def assert_message_roundtrip(msg: Any) -> None:
    """Assert that every schema payload field survives the round-trip byte-for-byte.

    Reconstruction rebuilds the message's ``_metadata`` with fresh timestamps and
    versions. A message built directly, without an aggregate raising it, has
    ``headers.id`` set to ``None``. Event and command equality compares that id.
    ``rebuilt == msg`` would assert ``None == None`` and pass vacuously.
    """
    serialized = msg.to_dict()
    json.dumps(serialized)
    rebuilt = type(msg).from_dict(_payload(serialized))
    assert _payload(rebuilt.to_dict()) == _payload(serialized)

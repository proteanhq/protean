"""A ``datetime.time`` field that an element class declares holds a time with no ``tzinfo``.

A field annotated on a plain mixin keeps a ``tzinfo``.
"""

from collections import deque
from datetime import UTC, date, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Annotated
from zoneinfo import ZoneInfo

import pytest
from pydantic import ConfigDict, field_validator

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    Projection,
    ValueObject,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Date, Dict, List, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.fields.naive_time import naive_time_validator
from tests.field.future_time_slot import FutureSlot
from tests.field.late_alias_slot import (
    AliasChildSlot,
    AliasDefaultSlot,
    AliasShift,
    AliasSlot,
    AliasWindow,
    BreakBoard,
    BreaksPlanned,
    PlanBreaks,
)
from tests.field.late_time_slot import LateChildSlot, LateSlot, LateWindow

MESSAGE = (
    "A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive "
    "`time`, and keep the time zone in a field of its own"
)
NUMBER_MESSAGE = "A `time` field takes a `time` or ISO 8601 text, not a number"

NINE = time(9)
AWARE_TIMES = [
    pytest.param(time(9, tzinfo=UTC), id="utc"),
    pytest.param(time(9, tzinfo=timezone(timedelta(hours=1))), id="fixed-offset"),
    # Python compares this one equal to ``time(9)``, because a named zone has no
    # offset without a date.
    pytest.param(time(9, tzinfo=ZoneInfo("Europe/Paris")), id="named-zone"),
]
AWARE_TEXTS = ["09:00:00Z", "09:00:00+01:00"]


class Seconds:
    """An object that Pydantic reads as a number."""

    def __float__(self):
        return 3600.0


type ClockTime = time
type NotedTime = Annotated[ClockTime, "local"]
type TimeTree = list[TimeTree]
type OpeningTime = Annotated[time, field(choices=[time(9), time(17)])]


class Shapes(Aggregate):
    one: time
    maybe: time | None = None
    items: list[time] | None = None
    maybe_items: list[time | None] | None = None
    uniques: set[time] | None = None
    maybe_uniques: set[time | None] | None = None
    named: dict[str, time] | None = None
    maybe_named: dict[str, time | None] | None = None


class FieldShapes(Aggregate):
    one: time = field(description="Opening time")
    maybe: time | None = field(default=None)
    items: list[time] = field(default_factory=list)
    maybe_items: list[time | None] = field(default_factory=list)
    uniques: set[time] = field(default_factory=set)
    maybe_uniques: set[time | None] = field(default_factory=set)
    named: dict[str, time] = field(default_factory=dict)
    maybe_named: dict[str, time | None] = field(default_factory=dict)


# Each field of the two classes above, with a function that wraps one value in
# the field's shape.
SHAPES = {
    "one": lambda value: value,
    "maybe": lambda value: value,
    "items": lambda value: [value],
    "maybe_items": lambda value: [None, value],
    "uniques": lambda value: {value},
    "maybe_uniques": lambda value: {None, value},
    "named": lambda value: {"mon": value},
    "maybe_named": lambda value: {"sun": None, "mon": value},
}


class Counter(Aggregate):
    name: str


class CounterSlot(Entity, part_of=Counter):
    opens: time


class Window(ValueObject):
    opens: time


class OpenCounter(Command, part_of=Counter):
    opens: time


class CounterOpened(Event, part_of=Counter):
    opens: time


class CounterBoard(Projection):
    counter_id: str = field(identifier=True, max_length=36)
    opens: time


class Shop(Aggregate, fact_events=True):
    opens: time
    breaks: list[time]
    closes: time = field(choices=[time(17), time(18)])


with pytest.warns(RemovedInProtean021Warning):

    class StrictShapes(Aggregate):
        model_config = ConfigDict(strict=True)

        items: list[time] = field(default_factory=list)
        uniques: set[time] = field(default_factory=set)
        named: dict[str, time] = field(default_factory=dict)


class Variants(Aggregate):
    chosen: time | None = field(default=None, choices=[time(9), time(17)])
    shared: OpeningTime | None = None
    shared_items: list[OpeningTime] = field(default_factory=list)
    shared_named: dict[str, OpeningTime] = field(default_factory=dict)
    factory_items = List(content_type=time)
    aliased_items = List(content_type=ClockTime)
    noted_items = List(content_type=NotedTime)
    nested_items = List(content_type=List(content_type=time))


@pytest.fixture(autouse=True)
def register(test_domain):
    for aggregate in (Shapes, FieldShapes, Counter, Shop, Variants, FutureSlot):
        test_domain.register(aggregate)
    test_domain.register(CounterSlot)
    test_domain.register(Window)
    test_domain.register(OpenCounter)
    test_domain.register(CounterOpened)
    test_domain.register(CounterBoard)
    test_domain.init(traverse=False)


@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("cls", [Shapes, FieldShapes])
class TestEachShape:
    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_the_constructor_refuses_an_aware_time(self, cls, name, aware):
        with pytest.raises(ValidationError) as exc:
            cls(**{"one": NINE, name: SHAPES[name](aware)})

        assert exc.value.messages == {name: [MESSAGE]}

    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_assignment_refuses_an_aware_time(self, cls, name, aware):
        slot = cls(**{"one": NINE, name: SHAPES[name](NINE)})

        with pytest.raises(ValidationError) as exc:
            setattr(slot, name, SHAPES[name](aware))

        assert exc.value.messages == {name: [MESSAGE]}
        held = getattr(slot, name)
        assert held == SHAPES[name](NINE)
        # A named zone compares equal to a naive time, so read each ``tzinfo``.
        items = held.values() if isinstance(held, dict) else held
        times = [held] if isinstance(held, time) else list(items)
        assert [item.tzinfo for item in times if item is not None] == [None]

    @pytest.mark.parametrize("text", [*AWARE_TEXTS, b"09:00:00Z"])
    def test_text_with_an_offset_is_refused(self, cls, name, text):
        with pytest.raises(ValidationError) as exc:
            cls(**{"one": NINE, name: SHAPES[name](text)})

        assert exc.value.messages == {name: [MESSAGE]}

    @pytest.mark.parametrize(
        "number", [3600, 3600.5, Decimal(3600), Fraction(3600), Seconds()]
    )
    def test_a_number_is_refused(self, cls, name, number):
        with pytest.raises(ValidationError) as exc:
            cls(**{"one": NINE, name: SHAPES[name](number)})

        assert exc.value.messages == {name: [NUMBER_MESSAGE]}

    @pytest.mark.parametrize(
        ("value", "held"),
        [
            (time(9), time(9)),
            (time(9, 0, 0, 500), time(9, 0, 0, 500)),
            ("09:00:00", time(9)),
            ("09:00:00.000500", time(9, 0, 0, 500)),
        ],
    )
    def test_a_naive_time_is_accepted(self, cls, name, value, held):
        slot = cls(**{"one": NINE, name: SHAPES[name](value)})

        assert getattr(slot, name) == SHAPES[name](held)


class TestEachElement:
    @pytest.mark.parametrize("aware", [*AWARE_TIMES, *AWARE_TEXTS])
    @pytest.mark.parametrize(
        ("cls", "extra"),
        [
            (CounterSlot, {}),
            (Window, {}),
            (OpenCounter, {}),
            (CounterOpened, {}),
            (CounterBoard, {"counter_id": "c-1"}),
        ],
    )
    def test_an_aware_time_is_refused(self, cls, extra, aware):
        with pytest.raises(ValidationError) as exc:
            cls(opens=aware, **extra)

        assert exc.value.messages == {"opens": [MESSAGE]}
        assert cls(opens="09:00:00", **extra).opens == NINE

    @pytest.mark.parametrize("aware", [*AWARE_TIMES, *AWARE_TEXTS])
    @pytest.mark.parametrize(
        ("cls", "extra"), [(CounterSlot, {}), (CounterBoard, {"counter_id": "c-1"})]
    )
    def test_assignment_refuses_an_aware_time(self, cls, extra, aware):
        element = cls(opens=NINE, **extra)

        with pytest.raises(ValidationError) as exc:
            element.opens = aware

        assert exc.value.messages == {"opens": [MESSAGE]}
        assert (element.opens, element.opens.tzinfo) == (NINE, None)


class TestItemsAddedInPlace:
    def test_an_aware_time_appended_to_a_list_is_refused(self):
        slot = FieldShapes(one=NINE, items=[NINE])

        with pytest.raises(ValidationError) as exc:
            slot.items.append(time(9, tzinfo=UTC))

        assert exc.value.messages == {"items": [MESSAGE]}
        assert slot.items == [NINE]


class TestOtherDeclarations:
    @pytest.mark.parametrize("aware", [*AWARE_TIMES, *AWARE_TEXTS])
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("chosen", SHAPES["one"]),
            ("shared", SHAPES["one"]),
            ("shared_items", SHAPES["items"]),
            ("shared_named", SHAPES["named"]),
            ("factory_items", SHAPES["items"]),
            ("aliased_items", SHAPES["items"]),
            ("noted_items", SHAPES["items"]),
            ("nested_items", lambda value: [[value]]),
        ],
    )
    def test_an_aware_time_is_refused(self, name, wrap, aware):
        with pytest.raises(ValidationError) as exc:
            Variants(**{name: wrap(aware)})

        assert exc.value.messages == {name: [MESSAGE]}
        assert getattr(Variants(**{name: wrap(NINE)}), name) == wrap(NINE)

    def test_a_field_with_choices_reads_naive_text(self):
        assert Variants(chosen="17:00:00").chosen == time(17)

    def test_a_field_with_choices_refuses_a_naive_time_outside_them(self):
        with pytest.raises(ValidationError) as exc:
            Variants(chosen=time(10))

        assert list(exc.value.messages) == ["chosen"]
        assert exc.value.messages["chosen"] != [MESSAGE]

    @pytest.mark.parametrize("aware", [*AWARE_TIMES, *AWARE_TEXTS])
    @pytest.mark.parametrize(
        ("name", "wrap"), [("opens", SHAPES["one"]), ("breaks", SHAPES["items"])]
    )
    def test_a_postponed_annotation_refuses_an_aware_time(self, name, wrap, aware):
        with pytest.raises(ValidationError) as exc:
            FutureSlot(**{"opens": NINE, name: wrap(aware)})

        assert exc.value.messages == {name: [MESSAGE]}

    def test_a_list_of_a_type_that_refers_to_itself_is_built(self, test_domain):
        class Tree(Aggregate):
            branches = List(content_type=TimeTree)

        test_domain.register(Tree)
        test_domain.init(traverse=False)

        assert Tree(branches=[[], [[]]]).branches == [[], [[]]]

    def test_a_list_of_a_type_whose_name_is_not_defined_yet_is_built(self):
        type Unready = Slot

        class Shelf(Aggregate):
            slots = List(content_type=Unready)

        Slot = time
        assert Shelf.model_fields["slots"].annotation == list[Unready]


class TestAnAnnotationThatResolvesAtInit:
    """The check starts at ``Domain.init()``, when the name resolves."""

    @pytest.fixture(autouse=True)
    def register_late(self, test_domain):
        for cls in (LateWindow, LateSlot, LateChildSlot):
            test_domain.register(cls)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            (time(9, tzinfo=UTC), MESSAGE),
            ("09:00:00Z", MESSAGE),
            (3600, NUMBER_MESSAGE),
        ],
    )
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("opens", SHAPES["one"]),
            ("breaks", SHAPES["items"]),
            ("named", SHAPES["maybe_named"]),
            ("aliased", SHAPES["one"]),
        ],
    )
    @pytest.mark.parametrize("kind", ["aggregate", "subclass", "fact event", "copy"])
    def test_an_aggregate_and_its_copies(self, kind, name, wrap, value, message):
        cls, extra = {
            "aggregate": (LateSlot, {}),
            "subclass": (LateChildSlot, {}),
            "fact event": (LateSlot._fact_event_cls, {"id": "s-1"}),
            "copy": (_value_object_from_entity(LateSlot), {"id": "s-1"}),
        }[kind]

        with pytest.raises(ValidationError) as exc:
            cls(**(extra | {"opens": NINE, name: wrap(value)}))

        assert exc.value.messages == {name: [message]}
        held = cls(**(extra | {"opens": NINE, name: wrap("09:00:00")}))
        assert getattr(held, name) == wrap(NINE)

    @pytest.mark.parametrize(
        ("name", "wrap"), [("opens", SHAPES["one"]), ("breaks", SHAPES["items"])]
    )
    def test_a_value_object(self, name, wrap):
        with pytest.raises(ValidationError) as exc:
            LateWindow(**{"opens": NINE, name: wrap(time(9, tzinfo=UTC))})

        assert exc.value.messages == {name: [MESSAGE]}
        assert LateWindow(opens=NINE).opens == NINE

    def test_a_plain_mixins_field_holds_an_aware_time(self):
        aware = time(9, tzinfo=UTC)

        assert LateSlot(opens=NINE, checked=aware).checked == aware

    def test_a_name_that_the_defining_function_holds(self, test_domain):
        LocalTime = time

        class Stall(Aggregate):
            opens: "LocalTime"

        test_domain.register(Stall)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Stall(opens=LocalTime(9, tzinfo=UTC))

        assert exc.value.messages == {"opens": [MESSAGE]}

    def test_a_required_collection_keeps_its_floor(self, test_domain):
        LocalTime = time

        class Shift(ValueObject):
            breaks: "list[LocalTime]"

        class Stall(Aggregate):
            breaks: "list[LocalTime]"
            named: "dict[str, LocalTime]"
            uniques: "set[LocalTime] | None"

        class CornerStall(Stall):
            pass

        for cls in (Shift, Stall, CornerStall):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shift(breaks=[])
        assert list(exc.value.messages) == ["breaks"]

        for cls in (Stall, CornerStall):
            with pytest.raises(ValidationError) as exc:
                cls(breaks=[], named={}, uniques=set())
            assert set(exc.value.messages) == {"breaks", "named", "uniques"}

            with pytest.raises(ValidationError) as exc:
                cls(
                    breaks=[time(9, tzinfo=UTC)],
                    named={"mon": NINE},
                    uniques={NINE},
                )
            assert exc.value.messages == {"breaks": [MESSAGE]}

    @pytest.mark.parametrize("default", [{}, {"default": NINE}])
    @pytest.mark.parametrize("declare", [None, field])
    def test_a_mixin_that_annotates_the_field_again(
        self, test_domain, declare, default
    ):
        LocalTime = time

        class Plain:
            opens: time

        class Stall(Aggregate):
            opens: "LocalTime" = (
                declare(**default) if declare else default.get("default", ...)
            )

        class CornerStall(Plain, Stall):
            pass

        class NightStall(CornerStall):
            pass

        for cls in (Stall, CornerStall, NightStall):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        for cls in (Stall, CornerStall, NightStall):
            with pytest.raises(ValidationError) as exc:
                cls(opens=time(9, tzinfo=UTC))
            assert exc.value.messages == {"opens": [MESSAGE]}
            assert cls(opens="09:00:00").opens == NINE

    @pytest.mark.parametrize("declare", [None, field])
    def test_a_mixin_that_annotates_the_field_with_a_default(
        self, test_domain, declare
    ):
        LocalTime = time

        class Plain:
            opens: time = NINE

        class Stall(Aggregate):
            opens: "LocalTime" = declare() if declare else ...

        class CornerStall(Plain, Stall):
            pass

        for cls in (Stall, CornerStall):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        # The default makes the mixin's annotation declare the field.
        aware = time(9, tzinfo=UTC)
        assert CornerStall(opens=aware).opens == aware
        assert CornerStall().opens == NINE

    def test_an_aware_default_raises_at_init(self, test_domain):
        LocalTime = time

        class Stall(Aggregate):
            opens: "LocalTime" = time(9, tzinfo=UTC)

        test_domain.register(Stall)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`opens`" in str(exc.value)
        assert MESSAGE in str(exc.value)

    def test_a_naive_default_is_held(self, test_domain):
        LocalTime = time

        class Stall(Aggregate):
            opens: "LocalTime" = NINE

        test_domain.register(Stall)
        test_domain.init(traverse=False)

        assert Stall().opens == NINE


class TestAListOfATypeStatementThatResolvesAtInit:
    """The check starts at ``Domain.init()``, when the value of the ``type`` statement resolves."""

    @pytest.fixture(autouse=True)
    def register_late(self, test_domain):
        for cls in (
            AliasWindow,
            AliasSlot,
            AliasChildSlot,
            AliasDefaultSlot,
            AliasShift,
            PlanBreaks,
            BreaksPlanned,
            BreakBoard,
        ):
            test_domain.register(cls)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            (time(9, tzinfo=UTC), MESSAGE),
            ("09:00:00Z", MESSAGE),
            (3600, NUMBER_MESSAGE),
        ],
    )
    @pytest.mark.parametrize(
        ("element", "extra"),
        [
            (lambda: AliasSlot, {}),
            (lambda: AliasChildSlot, {}),
            (lambda: AliasDefaultSlot, {}),
            (lambda: AliasSlot._fact_event_cls, {"id": "s-1"}),
            (lambda: _value_object_from_entity(AliasSlot), {"id": "s-1"}),
            (lambda: AliasShift, {}),
            (lambda: AliasWindow, {}),
            (lambda: PlanBreaks, {}),
            (lambda: BreaksPlanned, {}),
            (lambda: BreakBoard, {"slot_id": "s-1"}),
        ],
        ids=[
            "aggregate",
            "subclass",
            "subclass with a mixin's default",
            "fact event",
            "copy",
            "entity",
            "value object",
            "command",
            "event",
            "projection",
        ],
    )
    def test_each_element(self, element, extra, value, message):
        cls = element()

        with pytest.raises(ValidationError) as exc:
            cls(**extra, breaks=[value])

        assert exc.value.messages == {"breaks": [message]}
        assert cls(**extra, breaks=[NINE]).breaks == [NINE]
        assert cls(**extra, breaks=["09:00:00"]).breaks == [NINE]

    @pytest.mark.parametrize("aware", [time(9, tzinfo=UTC), "09:00:00Z"])
    def test_assignment_refuses_an_aware_time(self, aware):
        slot = AliasSlot(breaks=[NINE])

        with pytest.raises(ValidationError) as exc:
            slot.breaks = [aware]

        assert exc.value.messages == {"breaks": [MESSAGE]}
        assert slot.breaks == [NINE]

    def test_a_list_of_lists(self):
        with pytest.raises(ValidationError) as exc:
            AliasSlot(nested=[[time(9, tzinfo=UTC)]])

        assert exc.value.messages == {"nested": [MESSAGE]}
        assert AliasSlot(nested=[[NINE]]).nested == [[NINE]]

    def test_the_field_keeps_its_options(self):
        assert AliasSlot.model_fields["breaks"].description == "Break times"
        assert AliasSlot().breaks == []
        assert AliasDefaultSlot().breaks == [time(10)]
        with pytest.raises(ValidationError) as exc:
            AliasSlot(breaks=[NINE, NINE, NINE])
        assert list(exc.value.messages) == ["breaks"]

    def test_an_aggregate_holds_the_value_object(self):
        window = AliasWindow(breaks=[NINE])

        assert AliasSlot(window=window).window == window

    def test_a_list_of_another_type_keeps_its_values(self):
        assert AliasSlot(notes=["09:00:00Z"]).notes == ["09:00:00Z"]

    def test_a_second_init_adds_no_second_check(self, test_domain):
        metadata = list(AliasSlot.model_fields["breaks"].metadata)
        assert naive_time_validator(AliasSlot.model_fields["breaks"]) in metadata

        test_domain.init(traverse=False)

        assert AliasSlot.model_fields["breaks"].metadata == metadata

    def test_a_name_that_is_still_undefined_at_init(self, test_domain):
        type Unready = Slot

        class Shelf(Aggregate):
            slots = List(content_type=Unready)

        test_domain.register(Shelf)
        test_domain.init(traverse=False)
        assert naive_time_validator(Shelf.model_fields["slots"]) is None

        Slot = time
        test_domain.init(traverse=False)
        with pytest.raises(ValidationError) as exc:
            Shelf(slots=[Slot(9, tzinfo=UTC)])
        assert exc.value.messages == {"slots": [MESSAGE]}

    @pytest.mark.parametrize("unique", [False, True])
    @pytest.mark.parametrize("registered", [False, True])
    @pytest.mark.parametrize("named_by_text", [False, True])
    def test_a_copy_made_before_init(
        self, test_domain, named_by_text, registered, unique
    ):
        type Slots = Unready

        class Shelf(Aggregate):
            slots = List(content_type="time" if named_by_text else Slots, unique=unique)

        Unready = time
        ShelfCopy = _value_object_from_entity(Shelf)

        class Holder(Aggregate):
            shelf = ValueObjectField(ShelfCopy)

        test_domain.register(Shelf)
        test_domain.register(ShelfCopy if registered else Holder)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            ShelfCopy(id="s-1", slots=[Unready(9, tzinfo=UTC)])
        assert exc.value.messages == {"slots": [MESSAGE]}
        assert ShelfCopy(id="s-1", slots=[NINE]).slots == [NINE]
        assert ShelfCopy(id="s-1").slots == (None if unique else [])

    @pytest.mark.parametrize("base", [Aggregate, ValueObject])
    @pytest.mark.parametrize("in_dict", [False, True])
    def test_a_value_object_whose_name_is_a_time_in_the_function(
        self, test_domain, base, in_dict
    ):
        """A ``ValueObject("<name>")`` item takes the registered class, and an inherited default of that class stays legal."""

        class Slot(ValueObject):
            label = String()

        slot = Slot(label="Tea")
        value = {"mon": slot} if in_dict else [slot]
        test_domain.register(Slot)
        # Protean reads the function's names when it creates a class, so only
        # ``TopShelf`` finds ``Slot`` bound to ``time``.
        del Slot

        class Shelf(base):
            slots = (
                Dict(value_type=ValueObjectField("Slot"))
                if in_dict
                else List(content_type=ValueObjectField("Slot"))
            )

        class Defaults:
            slots = value

        Slot = time  # noqa: F841 - read by name

        class TopShelf(Defaults, Shelf):
            pass

        test_domain.register(TopShelf)
        test_domain.init(traverse=False)

        assert TopShelf().slots == value
        assert TopShelf(slots=value).slots == value

    def test_a_string_content_type(self, test_domain):
        class Shelf(ValueObject):
            slots = List(content_type="time", max_length=2, description="Slots")

        class Rack(Aggregate):
            slots = List(content_type="time", max_length=2, description="Slots")

        for cls in (Shelf, Rack):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        for cls in (Shelf, Rack):
            with pytest.raises(ValidationError) as exc:
                cls(slots=[time(9, tzinfo=UTC)])
            assert exc.value.messages == {"slots": [MESSAGE]}
            assert cls(slots=["09:00:00"]).slots == [NINE]
            assert cls().slots == []
            assert cls.model_fields["slots"].description == "Slots"
            with pytest.raises(ValidationError):
                cls(slots=[NINE, NINE, NINE])

    def test_a_string_that_names_something_bound_later(self, test_domain, monkeypatch):
        class Shelf(Aggregate):
            slots = List(content_type="BoundLater", max_length=2, description="Slots")

        class Defaults:
            slots = ["10:00:00"]

        class TopShelf(Defaults, Shelf):
            pass

        class OpenShelf(Shelf):
            slots = ...

        monkeypatch.setitem(globals(), "BoundLater", time)
        for cls in (Shelf, TopShelf, OpenShelf):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        for cls in (Shelf, TopShelf, OpenShelf):
            with pytest.raises(ValidationError) as exc:
                cls(slots=[time(9, tzinfo=UTC)])
            assert exc.value.messages == {"slots": [MESSAGE]}
            assert cls(slots=["09:00:00"]).slots == [NINE]
            assert cls.model_fields["slots"].description == "Slots"
        assert Shelf().slots == []
        assert TopShelf().slots == [time(10)]

    def test_a_mixins_aware_default_over_a_string_bound_later(
        self, test_domain, monkeypatch
    ):
        class Shelf(Aggregate):
            slots = List(content_type="BoundLater")

        class Defaults:
            slots = ["09:00:00Z"]

        class TopShelf(Defaults, Shelf):
            pass

        monkeypatch.setitem(globals(), "BoundLater", time)
        test_domain.register(TopShelf)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert MESSAGE in str(exc.value)

    def test_a_subclass_that_requires_the_field(self, test_domain):
        type Slots = Unready

        class Shelf(Aggregate):
            slots = List(content_type=Slots)

        class OpenShelf(Shelf):
            slots = ...

        Unready = time
        test_domain.register(OpenShelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            OpenShelf()
        assert exc.value.messages == {"slots": ["is required"]}
        assert OpenShelf(slots=[NINE]).slots == [NINE]

    def test_an_alias_of_a_dict(self, test_domain):
        type Slot = Unready
        type Named = dict[str, Slot]

        class Shelf(Aggregate):
            slots = List(content_type=Named)

        Unready = time
        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shelf(slots=[{"mon": Unready(9, tzinfo=UTC)}])
        assert exc.value.messages == {"slots": [MESSAGE]}
        assert Shelf(slots=[{"mon": NINE}]).slots == [{"mon": NINE}]

    def test_aliases_that_refer_to_each_other(self, test_domain):
        type Left = list[Right]
        type Right = list[Left]

        class Shelf(Aggregate):
            slots = List(content_type=Left)

        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        assert naive_time_validator(Shelf.model_fields["slots"]) is None
        assert Shelf(slots=[[[]]]).slots == [[[]]]

    def test_a_subclass_with_an_empty_body_keeps_the_options(self, test_domain):
        type Slots = Unready

        class Shelf(ValueObject):
            slots = List(content_type=Slots, description="Slots")

        class TopShelf(Shelf):
            pass

        Unready = time
        base_metadata = Shelf.model_fields["slots"].metadata
        own_metadata = TopShelf.model_fields["slots"].metadata
        before = list(base_metadata)
        test_domain.register(TopShelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            TopShelf(slots=[Unready(9, tzinfo=UTC)])
        assert exc.value.messages == {"slots": [MESSAGE]}
        assert TopShelf().slots == []
        assert TopShelf.model_fields["slots"].description == "Slots"
        # The domain does not hold the base, so the base gets no check.
        assert Shelf.model_fields["slots"].metadata is base_metadata
        assert base_metadata == before
        # Some Pydantic versions share one list between the base and the subclass.
        assert own_metadata == before

    def test_a_field_from_a_second_base_keeps_its_options(self, test_domain):
        type Slots = Unready

        class Plain:
            slots: str

        class Label(ValueObject):
            label = String()

        class Shelf(ValueObject):
            slots = List(content_type=Slots, max_length=2, description="Slots")

        class LabelledShelf(Plain, Label, Shelf):
            pass

        Unready = time
        for cls in (Label, Shelf, LabelledShelf):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        assert LabelledShelf().slots == []
        assert LabelledShelf.model_fields["slots"].description == "Slots"
        with pytest.raises(ValidationError) as exc:
            LabelledShelf(slots=[Unready(9, tzinfo=UTC)])
        assert exc.value.messages == {"slots": [MESSAGE]}

    @pytest.mark.parametrize("value", ["09:00:00Z", time(9, tzinfo=UTC)])
    @pytest.mark.parametrize("named_by_text", [True, False])
    def test_a_mixins_aware_default_raises_at_init(
        self, test_domain, value, named_by_text
    ):
        type Slots = Unready

        class Defaults:
            slots = [value]

        class Shelf(Aggregate):
            slots = List(content_type="time" if named_by_text else Slots)

        class TopShelf(Defaults, Shelf):
            pass

        Unready = time
        test_domain.register(TopShelf)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "`slots`" in str(exc.value)
        assert MESSAGE in str(exc.value)

    @pytest.mark.parametrize("mode", ["before", "wrap", "plain"])
    def test_a_mixins_aware_default_with_a_pydantic_validator(self, test_domain, mode):
        aware = time(9, tzinfo=UTC)

        def keep(cls, value):
            return value

        def call_next(cls, value, handler):
            return handler(value)

        class Defaults:
            slots = [aware]

        class Shelf(Aggregate):
            slots = List(content_type="time")

        with pytest.warns(RemovedInProtean021Warning):

            class TopShelf(Defaults, Shelf):
                read_slots = field_validator("slots", mode=mode)(
                    classmethod(call_next if mode == "wrap" else keep)
                )

        test_domain.register(TopShelf)
        test_domain.init(traverse=False)

        if mode == "plain":
            assert TopShelf().slots == [aware]
            return
        with pytest.raises(ValidationError) as exc:
            TopShelf()
        assert exc.value.messages == {"slots": [MESSAGE]}

    @pytest.mark.parametrize("from_function", [False, True])
    @pytest.mark.parametrize("named_by_text", [False, True])
    def test_an_aware_default_in_the_list_call(
        self, test_domain, named_by_text, from_function
    ):
        type Slots = Unready
        aware = [time(9, tzinfo=UTC)]

        class Shelf(Aggregate):
            slots = List(
                content_type="time" if named_by_text else Slots,
                default=(lambda: aware) if from_function else aware,
            )

        Unready = time
        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shelf()
        assert exc.value.messages == {"slots": [MESSAGE]}
        assert Shelf(slots=[NINE]).slots == [NINE]

    def test_a_value_object_built_before_init(self, test_domain):
        type Slots = Unready

        class Shelf(ValueObject):
            slots = List(content_type=Slots)

        Unready = time
        aware = Unready(9, tzinfo=UTC)
        assert Shelf(slots=[aware]).slots == [aware]

        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shelf(slots=[aware])
        assert exc.value.messages == {"slots": [MESSAGE]}


class TestAnInitThatRaises:
    @pytest.mark.parametrize("plain", [True, False])
    def test_the_next_init_adds_the_check(self, plain):
        LocalTime = time

        type Slots = Unready

        class Shelf(ValueObject):
            if plain:
                slots: "list[LocalTime]"
            else:
                slots = List(content_type=Slots)

        class Holder(Aggregate):
            shelf: Shelf

        class Refused(ValueObject):
            opens: "LocalTime" = time(9, tzinfo=UTC)

        Unready = time
        aware = Unready(9, tzinfo=UTC)
        assert Shelf(slots=[aware]).slots == [aware]

        failing = Domain(name="Failing")
        for cls in (Shelf, Refused):
            failing.register(cls)
        with pytest.raises(IncorrectUsageError):
            failing.init(traverse=False)

        domain = Domain(name="Retried")
        for cls in (Shelf, Holder):
            domain.register(cls)
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(ValidationError) as exc:
                Shelf(slots=[aware])
            assert exc.value.messages == {"slots": [MESSAGE]}
            shelf = Shelf(slots=[NINE])
            assert Holder(shelf=shelf).shelf == shelf


class TestAPlainAnnotationBesideAStaleSpec:
    """A mixin annotates the name, and another base declares it with a field function."""

    def test_the_field_refuses_an_aware_time(self, test_domain, monkeypatch):
        class Plain:
            opens: "BoundLater"  # noqa: F821 - bound after the class

        class Hours(ValueObject):
            opens: "BoundLater"  # noqa: F821 - bound after the class

        class Text(ValueObject):
            opens = String()

        class Both(Plain, Hours, Text):
            pass

        monkeypatch.setitem(globals(), "BoundLater", time)
        for cls in (Hours, Text, Both):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Both(opens=time(9, tzinfo=UTC))
        assert exc.value.messages == {"opens": [MESSAGE]}

    def test_an_aware_default_raises_at_init(self, test_domain):
        LocalTime = time

        class Plain:
            opens: "LocalTime"

        class Hours(ValueObject):
            opens: "LocalTime" = time(9, tzinfo=UTC)

        class Text(ValueObject):
            opens = String()

        class Both(Plain, Hours, Text):
            pass

        test_domain.register(Both)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "`opens`" in str(exc.value)
        assert MESSAGE in str(exc.value)


class TestCopiedClasses:
    @pytest.fixture(params=["fact event", "value object"])
    def copy_cls(self, request):
        if request.param == "fact event":
            return Shop._fact_event_cls
        return _value_object_from_entity(Shop)

    @pytest.mark.parametrize("aware", [*AWARE_TIMES, *AWARE_TEXTS])
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("opens", SHAPES["one"]),
            ("breaks", SHAPES["items"]),
            ("closes", SHAPES["one"]),
        ],
    )
    def test_the_copy_refuses_an_aware_time(self, copy_cls, name, wrap, aware):
        values = {"id": "s-1", "opens": NINE, "breaks": [NINE], "closes": time(17)}
        assert copy_cls(**values).opens == NINE

        with pytest.raises(ValidationError) as exc:
            copy_cls(**(values | {name: wrap(aware)}))

        assert exc.value.messages == {name: [MESSAGE]}


class TestAFieldAnnotatedOnAPlainMixin:
    """A bare annotation on the mixin gets no time check, and a ``field()`` call does."""

    class Bare:
        opens: time

    class Items:
        opens: list[time]

    class Declared:
        opens: time = field()

    def _kiosk_cls(self, test_domain, mixin):
        class Kiosk(mixin, Aggregate, fact_events=True):
            pass

        test_domain.register(Kiosk)
        test_domain.init(traverse=False)
        return Kiosk

    @pytest.mark.parametrize(
        ("mixin", "held", "text"),
        [
            (Bare, NINE, "09:00:00"),
            (Bare, time(9, tzinfo=UTC), "09:00:00+00:00"),
            (Items, [NINE], ["09:00:00"]),
            (Items, [time(9, tzinfo=UTC)], ["09:00:00+00:00"]),
            (Declared, NINE, "09:00:00"),
        ],
    )
    def test_the_aggregate_and_its_fact_event_hold_the_value(
        self, test_domain, mixin, held, text
    ):
        kiosk_cls = self._kiosk_cls(test_domain, mixin)
        kiosk = kiosk_cls(opens=held)
        test_domain.repository_for(kiosk_cls).add(kiosk)

        facts = test_domain.event_store.read(
            f"{kiosk_cls.meta_.stream_category}-fact-{kiosk.id}"
        )
        assert [fact.data["opens"] for fact in facts] == [text]

    def test_the_aggregate_applies_the_rule_of_a_field_call_on_the_mixin(
        self, test_domain
    ):
        kiosk_cls = self._kiosk_cls(test_domain, self.Declared)

        with pytest.raises(ValidationError) as exc:
            kiosk_cls(opens=time(9, tzinfo=UTC))

        assert exc.value.messages == {"opens": [MESSAGE]}


class TestADefaultThatReplacesAPlainMixins:
    """An element's own default wins over the default of a mixin it inherits."""

    class Plain:
        opens: time = time(1)
        closes: time | None = time(1)
        starts: date = date(2020, 1, 1)
        label: str = "mixin"

    class Declared:
        opens: time = field(default=time(1))
        closes: time | None = field(default=time(1))
        starts: date = field(default=date(2020, 1, 1))
        label: str = field(default="mixin")

    @pytest.fixture(params=[Plain, Declared])
    def mixin(self, request):
        return request.param

    def _held(self, test_domain, cls):
        test_domain.register(cls)
        test_domain.init(traverse=False)
        kiosk = cls()
        return kiosk.opens, kiosk.closes, kiosk.starts, kiosk.label

    def test_a_plain_default(self, test_domain, mixin):
        class Kiosk(mixin, Aggregate):
            opens: time = NINE
            closes: time | None = None
            starts: date = date(2026, 1, 1)
            label: str = "own"

        class CornerKiosk(Kiosk):
            pass

        own = (NINE, None, date(2026, 1, 1), "own")
        assert self._held(test_domain, Kiosk) == own
        assert self._held(test_domain, CornerKiosk) == own

    def test_a_field_default(self, test_domain, mixin):
        class Kiosk(mixin, Aggregate):
            opens: time = field(default=NINE)
            closes: time | None = field(default=None)
            starts: date = field(default=date(2026, 1, 1))
            label: str = "own"

        own = (NINE, None, date(2026, 1, 1), "own")
        assert self._held(test_domain, Kiosk) == own

    def test_a_field_function_as_the_annotation(self, test_domain, mixin):
        class Kiosk(mixin, Aggregate):
            opens: time = NINE
            closes: time | None = None
            starts: Date(default=date(2026, 1, 1))
            label: String(default=lambda: "own")

        own = (NINE, None, date(2026, 1, 1), "own")
        assert self._held(test_domain, Kiosk) == own

    def test_a_field_with_no_default_drops_the_mixins(self, test_domain, mixin):
        class Kiosk(mixin, Aggregate):
            opens: time = field(description="Opening time")
            starts: date | None = None
            label: str | None = None

        test_domain.register(Kiosk)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Kiosk()
        assert exc.value.messages == {"opens": ["is required"]}

        kiosk = Kiosk(opens=NINE)
        assert (kiosk.closes, kiosk.starts, kiosk.label) == (time(1), None, None)

    def test_the_empty_default_of_a_collection_field_replaces_the_mixins(
        self, test_domain
    ):
        class Stocked:
            tags = ("mixin",)
            prices = {"mixin": 1}

        class Kiosk(Stocked, Aggregate):
            tags = List(content_type=String())
            prices = Dict()

        test_domain.register(Kiosk)
        test_domain.init(traverse=False)
        kiosk = Kiosk()

        assert kiosk.tags == []
        assert kiosk.prices == {}


class TestAnOffsetInSeconds:
    @pytest.mark.parametrize("text", ["10:00:00+00:00:30", b"10:00:00+00:00:30"])
    @pytest.mark.parametrize("name", ["one", "items", "uniques", "named"])
    def test_an_element_class_field_refuses_the_text(self, name, text):
        with pytest.raises(ValidationError) as exc:
            Shapes(**{"one": NINE, name: SHAPES[name](text)})

        assert exc.value.messages == {name: [MESSAGE]}

    def test_the_constructor_refuses_the_text_of_a_plain_mixins_field(
        self, test_domain
    ):
        class Hours:
            opens: time

        class Kiosk(Hours, Aggregate):
            pass

        test_domain.register(Kiosk)
        test_domain.init(traverse=False)
        held = Kiosk(opens=time(10, tzinfo=timezone(timedelta(seconds=30)))).to_dict()
        assert held["opens"] == "10:00:00+00:00:30"

        with pytest.raises(ValidationError) as exc:
            Kiosk(**held)

        assert list(exc.value.messages) == ["opens"]


class TestDeclarations:
    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_an_aware_default_raises_at_class_creation(self, aware):
        with pytest.raises(IncorrectUsageError) as exc:

            class Late(Aggregate):
                opens: time = aware

        assert "`opens`" in str(exc.value)
        assert f"{MESSAGE}. Pass a value the field accepts." in str(exc.value)

    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_an_aware_field_default_raises_at_class_creation(self, aware):
        with pytest.raises(IncorrectUsageError) as exc:

            class Late(Aggregate):
                opens: time | None = field(default=aware)

        assert "`opens`" in str(exc.value)
        assert MESSAGE in str(exc.value)

    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_an_aware_choice_raises_at_class_creation(self, aware):
        with pytest.raises(IncorrectUsageError) as exc:

            class Late(Aggregate):
                opens: time = field(choices=[time(9), aware])

        assert "Field `opens` of `Late` declares the choice" in str(exc.value)
        assert str(exc.value).endswith(f"{MESSAGE}.")

    @pytest.mark.parametrize("aware", AWARE_TIMES)
    def test_an_aware_choice_of_a_list_item_raises_at_class_creation(self, aware):
        type LateTime = Annotated[time, field(choices=[aware])]

        with pytest.raises(IncorrectUsageError) as exc:

            class Late(Aggregate):
                breaks: list[LateTime]

        assert "breaks" in str(exc.value)
        assert MESSAGE in str(exc.value)

    def test_a_naive_default_is_held(self, test_domain):
        class Early(Aggregate):
            opens: time = NINE

        test_domain.register(Early)
        test_domain.init(traverse=False)

        assert Early().opens == NINE


class TestAStrictModel:
    @pytest.fixture(autouse=True)
    def register_strict(self, test_domain):
        test_domain.register(StrictShapes)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        ("name", "value", "kind"),
        [
            ("items", (NINE,), "list"),
            ("items", {NINE}, "list"),
            ("items", deque([NINE]), "list"),
            ("uniques", [NINE], "set"),
            ("uniques", frozenset({NINE}), "set"),
            ("named", MappingProxyType({"mon": NINE}), "dictionary"),
        ],
    )
    def test_another_collection_type_is_refused(self, name, value, kind):
        with pytest.raises(ValidationError) as exc:
            StrictShapes(**{name: value})

        assert f"Input should be a valid {kind}" in exc.value.messages[name][0]

    @pytest.mark.parametrize("name", ["items", "uniques", "named"])
    def test_the_declared_collection_type_is_accepted(self, name):
        wrap = SHAPES[name]

        assert getattr(StrictShapes(**{name: wrap("09:00:00")}), name) == wrap(NINE)


class TestOtherCollectionTypes:
    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("items", ("09:00:00",)),
            ("items", deque(["09:00:00"])),
            ("items", iter(["09:00:00"])),
            ("uniques", ["09:00:00"]),
            ("uniques", frozenset({"09:00:00"})),
            ("named", MappingProxyType({"mon": "09:00:00"})),
        ],
    )
    def test_a_model_that_is_not_strict_accepts_them(self, name, value):
        held = getattr(Shapes(one=NINE, **{name: value}), name)

        assert held == SHAPES[name](NINE)


class TestOtherValuesKeepPydanticsErrors:
    """Values with no ``tzinfo`` to refuse."""

    @pytest.mark.parametrize(
        "value", ["not a time", b"\xff", "25:00:00", True, object()]
    )
    def test_a_value_that_is_no_time(self, value):
        with pytest.raises(ValidationError) as exc:
            Shapes(one=value)

        (message,) = exc.value.messages["one"]
        assert message not in (MESSAGE, NUMBER_MESSAGE)

    @pytest.mark.parametrize("name", ["items", "uniques", "named"])
    def test_a_value_that_is_no_collection(self, name):
        with pytest.raises(ValidationError) as exc:
            Shapes(one=NINE, **{name: 5})

        (message,) = exc.value.messages[name]
        assert message not in (MESSAGE, NUMBER_MESSAGE)

    @pytest.mark.parametrize("name", ["one", "items"])
    def test_none_is_refused_where_the_annotation_refuses_it(self, name):
        value = [None] if name == "items" else None
        with pytest.raises(ValidationError) as exc:
            Shapes(**{"one": NINE, name: value})

        assert list(exc.value.messages) == [name]
        assert exc.value.messages[name] != [MESSAGE]

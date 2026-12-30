"""A ``timedelta`` field refuses text with a negative day count and a time other than zero.

``str(timedelta(days=-1, hours=1))`` is ``-1 day, 1:00:00``. Python reads that
text as 23 hours back, and Pydantic reads it as 25 hours back.
"""

from datetime import timedelta
from typing import Annotated

import pytest
from pydantic import BeforeValidator, ConfigDict

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    Projection,
    ValueObject,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import List, field
from protean.fields.spec import FieldSpec
from tests.field.late_timedelta_shift import LateChildShift, LateShift

MESSAGE = (
    "Text with a negative day count and a time has two readings. Write the "
    "value as an ISO 8601 duration, such as `-PT23H`"
)

LATE = timedelta(days=-1, hours=1)
HOUR = timedelta(hours=1)
AMBIGUOUS = "-1 day, 1:00:00"

type ShiftOffset = timedelta
type PresetOffset = Annotated[timedelta, field(choices=[LATE, HOUR])]


class Shift(Aggregate, fact_events=True):
    offset: timedelta
    maybe: timedelta | None = None
    preset: timedelta | None = field(default=None, choices=[LATE, HOUR])
    breaks: list[timedelta] | None = None
    maybe_breaks: list[timedelta | None] | None = None
    uniques: set[timedelta] | None = None
    named: dict[str, timedelta] | None = None
    preset_items = List(content_type=FieldSpec(timedelta, choices=[LATE, HOUR]))
    factory_items = List(content_type=timedelta)
    aliased: ShiftOffset | None = None
    shared: PresetOffset | None = None
    shared_items: list[PresetOffset] | None = None


# Each field of ``Shift``, with a function that wraps one value in its shape.
SHAPES = {
    "offset": lambda value: value,
    "maybe": lambda value: value,
    "preset": lambda value: value,
    "breaks": lambda value: [value],
    "maybe_breaks": lambda value: [None, value],
    "uniques": lambda value: {value},
    "named": lambda value: {"mon": value},
    "preset_items": lambda value: [value],
    "factory_items": lambda value: [value],
    "aliased": lambda value: value,
    "shared": lambda value: value,
    "shared_items": lambda value: [value],
}


class ShiftNote(Entity, part_of=Shift):
    offset: timedelta


class Window(ValueObject):
    offset: timedelta


class MoveShift(Command, part_of=Shift):
    offset: timedelta


class ShiftMoved(Event, part_of=Shift):
    offset: timedelta


class ShiftBoard(Projection):
    shift_id: str = field(identifier=True, max_length=36)
    offset: timedelta


class Roster(Aggregate):
    breaks: list[timedelta]
    capped: list[timedelta] | None = field(default=None, max_length=1)


with pytest.warns(RemovedInProtean021Warning):

    class StrictShift(Aggregate):
        model_config = ConfigDict(strict=True)

        preset_items = List(content_type=FieldSpec(timedelta, choices=[LATE, HOUR]))


class BareMixin:
    offset: timedelta
    grace: timedelta = HOUR
    breaks: list[timedelta]
    _draft: timedelta = HOUR


class MixedShift(BareMixin, Aggregate, fact_events=True):
    pass


class MixedChildShift(MixedShift):
    label: str = "child"


@pytest.fixture(autouse=True)
def register(test_domain):
    for cls in (
        Shift,
        ShiftNote,
        Window,
        MoveShift,
        ShiftMoved,
        ShiftBoard,
        Roster,
        StrictShift,
        MixedShift,
        MixedChildShift,
        LateShift,
        LateChildShift,
    ):
        test_domain.register(cls)
    test_domain.init(traverse=False)


class TestText:
    @pytest.mark.parametrize(
        "text",
        [
            AMBIGUOUS,
            "-2 days, 23:59:59.5",
            "-1 day 1:00:00",
            "-1d1:00:00",
            "-1 DAYS, 01:00:00",
            "-1 day, 00:00:00.000001",
            b"-1 day, 1:00:00",
        ],
    )
    def test_text_with_two_readings_is_refused(self, text):
        with pytest.raises(ValidationError) as exc:
            Shift(offset=text)

        assert exc.value.messages == {"offset": [MESSAGE]}

    @pytest.mark.parametrize(
        ("value", "held"),
        [
            ("-1 day", timedelta(days=-1)),
            ("-1 day, 0:00:00", timedelta(days=-1)),
            ("-1:00:00", timedelta(hours=-1)),
            ("1 day, 1:00:00", timedelta(days=1, hours=1)),
            ("-PT23H", LATE),
            ("-P1DT1H", timedelta(hours=-25)),
            ("-0 days, 1:00:00", timedelta(hours=-1)),
            (b"-PT23H", LATE),
            (LATE, LATE),
            (-3600, timedelta(hours=-1)),
        ],
    )
    def test_every_other_value_keeps_its_reading(self, value, held):
        assert Shift(offset=value).offset == held

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ("soon", "Input should be a valid timedelta, invalid digit in duration"),
            (
                "-1 day, 25:00:00",
                (
                    "Input should be a valid timedelta, durations may not exceed "
                    "999,999,999 hours"
                ),
            ),
            (
                "-9999999999 days, 1:00:00",
                (
                    "Input should be a valid timedelta, a numeric value in the "
                    "duration is too large"
                ),
            ),
            ("-1 day, 1:00:00\ud800", None),
            (None, "Input should be a valid timedelta"),
        ],
    )
    def test_a_value_that_is_no_duration_keeps_pydantics_error(self, value, message):
        with pytest.raises(ValidationError) as exc:
            Shift(offset=value)

        assert list(exc.value.messages) == ["offset"]
        [reported] = exc.value.messages["offset"]
        assert reported != MESSAGE
        assert message is None or reported == message

    def test_text_outside_the_range_of_timedelta_keeps_pydantics_error(self):
        with pytest.raises(OverflowError):
            Shift(offset="-999999999 days, 1:00:00")


@pytest.mark.parametrize("name", SHAPES)
class TestEachPosition:
    def test_the_constructor_refuses_the_text(self, name):
        with pytest.raises(ValidationError) as exc:
            Shift(**({"offset": HOUR} | {name: SHAPES[name](AMBIGUOUS)}))

        assert exc.value.messages == {name: [MESSAGE]}

    def test_assignment_refuses_the_text(self, name):
        shift = Shift(offset=HOUR)

        with pytest.raises(ValidationError) as exc:
            setattr(shift, name, SHAPES[name](AMBIGUOUS))

        assert exc.value.messages == {name: [MESSAGE]}

    def test_a_rebuild_refuses_the_text(self, name):
        data = Shift(offset=HOUR).to_dict() | {name: SHAPES[name](AMBIGUOUS)}

        with pytest.raises(ValidationError) as exc:
            Shift.from_dict(data, rebuild=True)

        assert exc.value.messages == {name: [MESSAGE]}

    @pytest.mark.parametrize("kind", ["fact event", "value object"])
    def test_a_copied_class_refuses_the_text(self, name, kind):
        copy_cls = (
            Shift._fact_event_cls
            if kind == "fact event"
            else _value_object_from_entity(Shift)
        )
        values = {"id": "s-1", "offset": HOUR}

        with pytest.raises(ValidationError) as exc:
            copy_cls(**(values | {name: SHAPES[name](AMBIGUOUS)}))

        # The item type of a shared type carries the check, so Pydantic adds the
        # index of the item.
        message = f"item 0: {MESSAGE}" if name == "shared_items" else MESSAGE
        assert exc.value.messages == {name: [message]}
        held = copy_cls(**(values | {name: SHAPES[name]("-PT23H")}))
        assert getattr(held, name) == SHAPES[name](LATE)

    def test_the_iso_8601_text_loads(self, name):
        shift = Shift(**({"offset": HOUR} | {name: SHAPES[name]("-PT23H")}))

        assert getattr(shift, name) == SHAPES[name](LATE)

    def test_the_text_that_to_dict_writes_loads_equal(self, name):
        shift = Shift(**({"offset": HOUR} | {name: SHAPES[name](LATE)}))

        loaded = Shift.from_dict(shift.to_dict(), rebuild=True)

        assert getattr(loaded, name) == SHAPES[name](LATE)


class TestEachElement:
    @pytest.mark.parametrize(
        ("cls", "extra"),
        [
            (ShiftNote, {}),
            (Window, {}),
            (MoveShift, {}),
            (ShiftMoved, {}),
            (ShiftBoard, {"shift_id": "s-1"}),
        ],
    )
    def test_the_text_is_refused(self, cls, extra):
        with pytest.raises(ValidationError) as exc:
            cls(**extra, offset=AMBIGUOUS)

        assert exc.value.messages == {"offset": [MESSAGE]}
        assert cls(**extra, offset="-PT23H").offset == LATE

    def test_a_value_object_refuses_the_text_in_from_dict(self):
        with pytest.raises(ValidationError) as exc:
            Window.from_dict({"offset": AMBIGUOUS})

        assert exc.value.messages == {"offset": [MESSAGE]}


class TestAPlainMixin:
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("offset", SHAPES["offset"]),
            ("grace", SHAPES["offset"]),
            ("breaks", SHAPES["breaks"]),
        ],
    )
    @pytest.mark.parametrize("kind", ["aggregate", "subclass", "fact event"])
    def test_the_text_is_refused(self, kind, name, wrap):
        cls, extra = {
            "aggregate": (MixedShift, {}),
            "subclass": (MixedChildShift, {}),
            "fact event": (MixedShift._fact_event_cls, {"id": "s-1"}),
        }[kind]
        values = extra | {"offset": HOUR, "breaks": [HOUR]}

        with pytest.raises(ValidationError) as exc:
            cls(**(values | {name: wrap(AMBIGUOUS)}))

        assert exc.value.messages == {name: [MESSAGE]}
        assert getattr(cls(**(values | {name: wrap("-PT23H")})), name) == wrap(LATE)

    def test_the_default_and_the_item_floor_stay(self):
        assert MixedShift(offset=LATE, breaks=[HOUR]).grace == HOUR

        with pytest.raises(ValidationError) as exc:
            MixedShift(offset=LATE, breaks=[])

        assert exc.value.messages == {
            "breaks": ["List should have at least 1 item after validation, not 0"]
        }

    def test_a_private_name_stays_a_plain_attribute(self):
        assert MixedShift._draft == HOUR


class TestAnAnnotationThatResolvesAtInit:
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("offset", SHAPES["offset"]),
            ("breaks", SHAPES["breaks"]),
            ("named", SHAPES["named"]),
            ("aliased", SHAPES["offset"]),
        ],
    )
    @pytest.mark.parametrize("kind", ["aggregate", "subclass", "fact event"])
    def test_the_text_is_refused(self, kind, name, wrap):
        cls, extra = {
            "aggregate": (LateShift, {}),
            "subclass": (LateChildShift, {}),
            "fact event": (LateShift._fact_event_cls, {"id": "s-1"}),
        }[kind]
        values = extra | {"offset": HOUR}

        with pytest.raises(ValidationError) as exc:
            cls(**(values | {name: wrap(AMBIGUOUS)}))

        assert exc.value.messages == {name: [MESSAGE]}
        assert getattr(cls(**(values | {name: wrap("-PT23H")})), name) == wrap(LATE)

    @pytest.mark.parametrize("named_by_text", [False, True])
    def test_a_list_whose_item_type_resolves_at_init(self, test_domain, named_by_text):
        type Lengths = Unready

        class Break(Aggregate):
            lengths = List(content_type="timedelta" if named_by_text else Lengths)

        class Defaults:
            lengths = ["-PT23H"]

        class LongBreak(Defaults, Break):
            pass

        Unready = timedelta
        for cls in (Break, LongBreak):
            test_domain.register(cls)
        BreakCopy = _value_object_from_entity(Break)
        test_domain.register(BreakCopy)
        test_domain.init(traverse=False)

        for cls, extra in ((Break, {}), (LongBreak, {}), (BreakCopy, {"id": "b-1"})):
            with pytest.raises(ValidationError) as exc:
                cls(**extra, lengths=[AMBIGUOUS])
            assert exc.value.messages == {"lengths": [MESSAGE]}
            assert cls(**extra, lengths=["-PT23H"]).lengths == [LATE]
        assert LongBreak().lengths == [LATE]

    def test_a_list_default_with_two_readings_raises_at_init(self, test_domain):
        class Break(Aggregate):
            lengths = List(content_type="timedelta")

        class Defaults:
            lengths = [AMBIGUOUS]

        class LongBreak(Defaults, Break):
            pass

        test_domain.register(LongBreak)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert MESSAGE in str(exc.value)

    def test_a_second_init_adds_no_second_check(self, test_domain):
        def checks():
            metadata = LateShift.model_fields["offset"].metadata
            return [item for item in metadata if isinstance(item, BeforeValidator)]

        assert len(checks()) == 1

        test_domain.init(traverse=False)

        assert len(checks()) == 1

    def test_a_default_with_two_readings_raises_at_init(self, test_domain):
        LocalDuration = timedelta

        class Break(Aggregate):
            length: "LocalDuration" = AMBIGUOUS

        test_domain.register(Break)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert MESSAGE in str(exc.value)


class TestDeclarations:
    def test_a_default_with_two_readings_raises_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Break(Aggregate):
                length: timedelta = AMBIGUOUS

        assert MESSAGE in str(exc.value)

    def test_a_required_list_refuses_no_items(self):
        with pytest.raises(ValidationError) as exc:
            Roster(breaks=[])

        assert exc.value.messages == {
            "breaks": ["List should have at least 1 item after validation, not 0"]
        }

    def test_a_list_keeps_its_max_length(self):
        with pytest.raises(ValidationError) as exc:
            Roster(breaks=[HOUR], capped=[HOUR, LATE])

        assert exc.value.messages == {
            "capped": ["List should have at most 1 item after validation, not 2"]
        }

    def test_choice_items_of_a_strict_model_refuse_all_text(self):
        for text in (AMBIGUOUS, "-PT23H"):
            with pytest.raises(ValidationError) as exc:
                StrictShift(preset_items=[text])

            assert list(exc.value.messages) == ["preset_items"]
            assert exc.value.messages["preset_items"] != [MESSAGE]
        assert StrictShift(preset_items=[LATE]).preset_items == [LATE]

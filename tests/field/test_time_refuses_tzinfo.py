"""A ``datetime.time`` field holds a time with no ``tzinfo``, in every shape and on every element."""

from datetime import UTC, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    Projection,
    ValueObject,
    value_object_from_entity,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import List, field
from tests.field.future_time_slot import FutureSlot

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


class CounterSlot(Entity):
    opens: time


class Window(ValueObject):
    opens: time


class OpenCounter(Command):
    opens: time


class CounterOpened(Event):
    opens: time


class CounterBoard(Projection):
    counter_id: str = field(identifier=True, max_length=36)
    opens: time


class Shop(Aggregate, fact_events=True):
    opens: time
    breaks: list[time]
    closes: time = field(choices=[time(17), time(18)])


class Variants(Aggregate):
    chosen: time | None = field(default=None, choices=[time(9), time(17)])
    shared: OpeningTime | None = None
    shared_items: list[OpeningTime] = field(default_factory=list)
    shared_named: dict[str, OpeningTime] = field(default_factory=dict)
    factory_items = List(content_type=time)


@pytest.fixture(autouse=True)
def register(test_domain):
    for aggregate in (Shapes, FieldShapes, Counter, Shop, Variants, FutureSlot):
        test_domain.register(aggregate)
    test_domain.register(CounterSlot, part_of=Counter)
    test_domain.register(Window)
    test_domain.register(OpenCounter, part_of=Counter)
    test_domain.register(CounterOpened, part_of=Counter)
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
        assert getattr(slot, name) == SHAPES[name](NINE)

    @pytest.mark.parametrize("text", AWARE_TEXTS)
    def test_text_with_an_offset_is_refused(self, cls, name, text):
        with pytest.raises(ValidationError) as exc:
            cls(**{"one": NINE, name: SHAPES[name](text)})

        assert exc.value.messages == {name: [MESSAGE]}

    @pytest.mark.parametrize("number", [3600, 3600.5, Decimal(3600)])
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


class TestCopiedClasses:
    @pytest.fixture(params=["fact event", "value object"])
    def copy_cls(self, request):
        if request.param == "fact event":
            return Shop._fact_event_cls
        return value_object_from_entity(Shop)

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
    """The field gets no time check."""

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

    def test_a_fact_event_applies_the_rule_of_a_field_call_on_the_mixin(
        self, test_domain
    ):
        kiosk_cls = self._kiosk_cls(test_domain, self.Declared)
        kiosk = kiosk_cls(opens=time(9, tzinfo=UTC))

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(kiosk_cls).add(kiosk)

        assert exc.value.messages == {"opens": [MESSAGE]}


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


class TestOtherValuesKeepPydanticsErrors:
    """Values with no ``tzinfo`` to refuse."""

    @pytest.mark.parametrize("value", ["not a time", "25:00:00", True, object()])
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

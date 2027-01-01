import datetime
import json
from decimal import Decimal
from enum import Enum, IntEnum, StrEnum
from typing import Annotated, Any, Literal, NewType
from uuid import UUID

import pytest
from pydantic import ConfigDict

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field


class StatusChoices(Enum):
    PENDING = "Pending"
    SUCCESS = "Success"
    ERROR = "Error"


class StatusVO(ValueObject):
    status: StatusChoices | None = None


class StatusVOWithListChoices(ValueObject):
    status: str | None = field(
        max_length=10, choices=["Pending", "Success", "Error"], default=None
    )


def test_choices_as_enum():
    """The field holds the Enum member."""
    vo = StatusVO(status="Pending")
    assert vo.status is StatusChoices.PENDING

    with pytest.raises(ValidationError):
        StatusVO(status="Failure")


def test_choices_as_list():
    vo = StatusVOWithListChoices(status="Pending")
    assert vo.status == "Pending"

    with pytest.raises(ValidationError):
        StatusVOWithListChoices(status="Failure")


class Priority(Enum):
    LOW = 1
    HIGH = 2


class Size(StrEnum):
    S = "S"
    M = "M"


def _list_spec(item, **options):
    """Return the spec of a list whose items follow the spec ``item``."""
    return FieldSpec(
        list[item.resolve_type()], content_type=item, default=list, **options
    )


def _date_spec(**options):
    return FieldSpec(datetime.date, required=True, **options)


def _status_spec(enum_cls):
    return FieldSpec(str, field_kind="status", choices=enum_cls, required=True)


class TestChoicesTakeTheFieldType:
    @pytest.mark.parametrize(
        ("annotation", "choices", "culprit"),
        [
            (int, [True, 1], "True"),
            (float, [1, 2.5], "1"),
            (str | None, ["S", None], "None"),
            (str, [1, 2], "1"),
            (str, ["S", Size.M], "<Size.M: 'M'>"),
            (datetime.date, [datetime.datetime(2026, 1, 1)], "datetime.datetime"),
        ],
        ids=["bool-on-int", "int-on-float", "none", "int-on-str", "strenum", "dt"],
    )
    def test_a_choice_of_another_type_raises_naming_field_and_choice(
        self, annotation, choices, culprit
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Sized",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"size": annotation},
                    "size": field(choices=choices),
                },
            )

        message = str(exc.value)
        assert "`size`" in message
        assert f"choice {culprit}" in message

    def test_choices_of_the_field_type_bound_the_value(self, test_domain):
        class Shirt(Aggregate):
            size: str = field(choices=["S", "M", "L"])

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert Shirt(size="S").size == "S"
        with pytest.raises(ValidationError) as exc:
            Shirt(size="X")
        assert list(exc.value.messages) == ["size"]

    @pytest.mark.parametrize(
        ("annotation", "choices"),
        [
            (Decimal, [Decimal("1.5"), Decimal("2.5")]),
            (datetime.date, [datetime.date(2026, 1, 1)]),
            (Priority, [Priority.LOW, Priority.HIGH]),
        ],
        ids=["decimal", "date", "enum"],
    )
    def test_choices_of_the_exact_type_build(self, annotation, choices):
        cls = type(
            "Sized",
            (Aggregate,),
            {
                "__module__": __name__,
                "__annotations__": {"size": annotation},
                "size": field(choices=choices),
            },
        )

        assert cls.__protean_field_meta__["size"].choices == choices

    def test_datetime_choices_build_on_a_datetime_field(self):
        class Meeting(Aggregate):
            at: datetime.datetime | None = field(
                choices=[datetime.datetime(2026, 1, 1, 9)], default=None
            )

        assert "at" in Meeting.__protean_field_meta__

    def test_a_string_field_spec_over_an_integer_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                level = FieldSpec(str, choices=Priority)

        message = str(exc.value)
        assert "`level`" in message
        assert "choice 1," in message

    def test_a_list_item_spec_over_an_integer_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                levels = _list_spec(FieldSpec(str, choices=Priority, required=True))

        message = str(exc.value)
        assert "`levels`" in message
        assert "choice 1," in message

    def test_a_dict_value_spec_with_an_integer_choice_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                levels = FieldSpec(
                    dict | list,
                    content_type=FieldSpec(str, choices=["a", 1]),
                    default=dict,
                )

        message = str(exc.value)
        assert "`levels`" in message
        assert "choice 1," in message

    def test_choices_from_a_generator_on_a_field_spec_bound_the_value(
        self, test_domain
    ):
        class Shirt(Aggregate):
            size = FieldSpec(str, choices=(size for size in ["S", "M"]))

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert Shirt(size="M").size == "M"
        with pytest.raises(ValidationError) as exc:
            Shirt(size="X")
        assert list(exc.value.messages) == ["size"]

    def test_an_integer_field_over_an_integer_enum_builds(self):
        class Task(Aggregate):
            level = FieldSpec(int, choices=Priority)

        assert "level" in Task.__protean_field_meta__

    def test_an_optional_field_accepts_none_outside_its_choices(self, test_domain):
        class Shirt(Aggregate):
            size: str | None = field(choices=["S", "M"])

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert Shirt(size=None).size is None

    def test_a_status_field_takes_enum_values_of_any_type(self, test_domain):
        class Task(Aggregate):
            priority = FieldSpec(
                str, field_kind="status", choices=Priority, default=Priority.LOW.value
            )

        test_domain.register(Task)
        test_domain.init(traverse=False)

        assert Task(priority=2).priority == 2


class TestChoicesForm:
    def test_an_enum_class_names_the_enum_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`level: Priority`"):

            class Task(Aggregate):
                level: str = field(choices=Priority)

    def test_a_transition_map_beside_a_choices_field_builds(self, test_domain):
        class Ticket(Aggregate):
            level: Priority = field(
                default=Priority.LOW, transitions={Priority.LOW: [Priority.HIGH]}
            )
            size: str = field(choices=["S", "M"])

        test_domain.register(Ticket)
        test_domain.init(traverse=False)

        ticket = Ticket(size="S")
        assert ticket.level == Priority.LOW
        assert ticket.size == "S"

    def test_a_default_outside_the_choices_raises(self):
        with pytest.raises(IncorrectUsageError, match="`size`"):

            class Shirt(Aggregate):
                size: str = field(choices=["S", "M"], default="X")

    def test_a_choice_of_another_type_is_named_before_a_bad_default(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shirt(Aggregate):
                size: str = field(choices=["S", 1], default="X")

        assert "the choice 1, of type `int`" in str(exc.value)

    def test_a_tuple_names_the_list_form(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shirt(Aggregate):
                size: str = field(choices=("S", "M"))

        assert '`choices=["S", "M"]`' in str(exc.value)

    def test_a_set_raises_naming_the_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shirt(Aggregate):
                size: str = field(choices={"S", "M"})

        message = str(exc.value)
        assert "`size`" in message
        assert "takes a non-empty list" in message

    def test_an_empty_list_raises_naming_the_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shirt(Aggregate):
                size: str = field(choices=[])

        message = str(exc.value)
        assert "`size`" in message
        assert "as an empty list, which accepts no value" in message

    @pytest.mark.parametrize(
        ("python_type", "choices"),
        [
            (int | str, [1, "a"]),
            (Any, [1]),
            (Literal["a", "b"], ["a"]),
            (NewType("Code", str), ["a"]),
        ],
        ids=["union", "any", "literal", "newtype"],
    )
    def test_choices_on_a_type_no_value_has_raise(self, python_type, choices):
        with pytest.raises(IncorrectUsageError) as exc:

            class Coded(Aggregate):
                code = FieldSpec(python_type, choices=choices)

        message = str(exc.value)
        assert "`code`" in message
        assert "no value has exactly this type" in message

    @pytest.mark.parametrize(
        "declaration",
        [
            FieldSpec(list[str], choices=["a"], default=list),
            FieldSpec(dict | list, choices=["a"], default=dict),
        ],
        ids=["list", "dict"],
    )
    def test_choices_on_a_collection_field_spec_name_an_enum_item_type(
        self, declaration
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type("Tagged", (Aggregate,), {"__module__": __name__, "tags": declaration})

        message = str(exc.value)
        assert "`tags`" in message
        assert "`list[Size]`" in message

    @pytest.mark.parametrize(
        ("annotation", "item_form"),
        [
            (list[str], "list[Size]"),
            (set[str], "set[Size]"),
            (dict[str, str], "dict[str, Size]"),
        ],
        ids=["list", "set", "dict"],
    )
    def test_choices_on_a_collection_name_an_enum_item_type(
        self, annotation, item_form
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Tagged",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"tags": annotation},
                    "tags": field(choices=["a", "b"]),
                },
            )

        message = str(exc.value)
        assert "`tags`" in message
        assert f"`{item_form}`" in message


class Slot(Aggregate):
    opens: datetime.time = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date = field(
        choices=[datetime.date(2024, 5, 1), datetime.date(2024, 6, 1)]
    )
    length: datetime.timedelta = field(
        choices=[datetime.timedelta(hours=1), datetime.timedelta(hours=2)]
    )
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])


class OptionalSlot(Aggregate):
    opens: datetime.time | None = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date | None = field(
        choices=[datetime.date(2024, 5, 1), datetime.date(2024, 6, 1)]
    )
    length: datetime.timedelta | None = field(
        choices=[datetime.timedelta(hours=1), datetime.timedelta(hours=2)]
    )
    price: Decimal | None = field(choices=[Decimal("1.50"), Decimal("2.00")])


class SlotLine(Entity, part_of=Slot):
    opens: datetime.time = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date = field(choices=[datetime.date(2024, 6, 1)])
    length: datetime.timedelta = field(choices=[datetime.timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])


class SlotTerms(ValueObject):
    opens: datetime.time = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date = field(choices=[datetime.date(2024, 6, 1)])
    length: datetime.timedelta = field(choices=[datetime.timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])


class OpenSlot(Command, part_of=Slot):
    opens: datetime.time = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date = field(choices=[datetime.date(2024, 6, 1)])
    length: datetime.timedelta = field(choices=[datetime.timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])


class SlotOpened(Event, part_of=Slot):
    opens: datetime.time = field(choices=[datetime.time(9), datetime.time(11)])
    day: datetime.date = field(choices=[datetime.date(2024, 6, 1)])
    length: datetime.timedelta = field(choices=[datetime.timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])


SLOT = {
    "opens": datetime.time(11),
    "day": datetime.date(2024, 6, 1),
    "length": datetime.timedelta(hours=2),
    "price": Decimal("2.00"),
}
SLOT_JSON = {
    "opens": "11:00:00",
    "day": "2024-06-01",
    "length": "PT2H",
    "price": "2.00",
}


class TestChoicesReadTheTextOfTheFieldType:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Slot)
        test_domain.register(OptionalSlot)
        test_domain.register(SlotLine)
        test_domain.register(SlotTerms)
        test_domain.register(OpenSlot)
        test_domain.register(SlotOpened)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("name", SLOT)
    @pytest.mark.parametrize(
        "element_cls",
        [Slot, OptionalSlot, SlotLine, SlotTerms, OpenSlot, SlotOpened],
    )
    def test_an_element_rebuilds_from_its_own_json(self, element_cls, name):
        payload = json.loads(json.dumps(element_cls(**SLOT).to_dict()))
        payload.pop("_metadata", None)
        assert payload[name] == SLOT_JSON[name]

        # Only the field under test carries text, so each type fails alone.
        rebuilt = element_cls(**{**payload, **SLOT, name: payload[name]})

        assert getattr(rebuilt, name) == SLOT[name]
        assert type(getattr(rebuilt, name)) is type(SLOT[name])

    def test_an_aggregate_rebuilds_from_its_whole_json(self):
        slot = Slot(**SLOT)

        assert Slot(**json.loads(json.dumps(slot.to_dict()))).to_dict() == (
            slot.to_dict()
        )

    def test_raise_accepts_an_event_with_choices(self):
        slot = Slot(**SLOT)

        slot.raise_(SlotOpened(**SLOT))

        [event] = slot._events
        assert {name: getattr(event, name) for name in SLOT} == SLOT

    @pytest.mark.parametrize("name", SLOT)
    @pytest.mark.parametrize("element_cls", [Slot, OptionalSlot])
    def test_assigning_the_json_form_holds_the_choice(self, element_cls, name):
        other = {
            "opens": datetime.time(9),
            "day": datetime.date(2024, 5, 1),
            "length": datetime.timedelta(hours=1),
            "price": Decimal("1.50"),
        }
        slot = element_cls(**other)

        setattr(slot, name, SLOT_JSON[name])

        assert getattr(slot, name) == SLOT[name]
        assert type(getattr(slot, name)) is type(SLOT[name])

    @pytest.mark.parametrize("name", SLOT)
    def test_an_optional_field_still_accepts_none(self, name):
        assert getattr(OptionalSlot(**{**SLOT, name: None}), name) is None

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("opens", "11:00"),
            ("day", "2024-06-01T00:00:00"),
            ("length", "PT120M"),
            ("price", "2.0"),
            ("price", "2"),
        ],
    )
    def test_another_text_of_the_value_gives_the_declared_choice(self, name, text):
        value = getattr(Slot(**{**SLOT, name: text}), name)

        assert value == SLOT[name]
        assert str(value) == str(SLOT[name])

    def test_a_number_equal_to_a_decimal_choice_gives_the_choice(self):
        assert str(Slot(**{**SLOT, "price": 2}).price) == "2.00"

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("opens", "noon"),
            ("opens", "10:00:00"),
            ("opens", "11:00:00Z"),
            ("day", "June"),
            ("day", "2024-07-01"),
            ("day", "2024-06-01T10:00:00"),
            ("length", "long"),
            ("length", "PT3H"),
            ("price", "cheap"),
            ("price", "3.00"),
        ],
    )
    def test_text_of_no_choice_raises_on_the_field(self, name, text):
        with pytest.raises(ValidationError) as exc:
            Slot(**{**SLOT, name: text})
        assert list(exc.value.messages) == [name]

        slot = Slot(**SLOT)
        with pytest.raises(ValidationError) as exc:
            setattr(slot, name, text)
        assert list(exc.value.messages) == [name]
        assert getattr(slot, name) == SLOT[name]

    @pytest.mark.parametrize(
        ("name", "number"),
        [("opens", 39600), ("day", 1717200000), ("length", 7200)],
    )
    def test_a_number_raises_on_the_field(self, name, number):
        with pytest.raises(ValidationError) as exc:
            Slot(**{**SLOT, name: number})
        assert list(exc.value.messages) == [name]

    @pytest.mark.parametrize(
        ("annotation", "choice", "outside", "unreadable"),
        [
            (datetime.time, datetime.time(11), "10:00:00", "noon"),
            (datetime.date, datetime.date(2024, 6, 1), "2024-07-01", "June"),
            (datetime.timedelta, datetime.timedelta(hours=2), "PT3H", "long"),
            (Decimal, Decimal("2.00"), "3.00", "cheap"),
        ],
        ids=["time", "date", "timedelta", "decimal"],
    )
    def test_error_messages_tell_a_wrong_type_from_a_value_outside_the_choices(
        self, annotation, choice, outside, unreadable
    ):
        terms = type(
            "Terms",
            (ValueObject,),
            {
                "__module__": __name__,
                "__annotations__": {"value": annotation},
                "value": field(
                    choices=[choice],
                    error_messages={"choices": "not offered", "type": "not readable"},
                ),
            },
        )

        with pytest.raises(ValidationError) as exc:
            terms(value=outside)
        assert exc.value.messages == {"value": ["not offered"]}

        with pytest.raises(ValidationError) as exc:
            terms(value=unreadable)
        assert exc.value.messages == {"value": ["not readable"]}

    def test_a_field_spec_over_an_enum_of_dates_reads_text(self):
        class Holiday(Enum):
            NEW_YEAR = datetime.date(2024, 1, 1)
            LABOUR_DAY = datetime.date(2024, 5, 1)

        class Closure(ValueObject):
            day = FieldSpec(datetime.date, choices=Holiday)

        assert Closure(day="2024-05-01").day == datetime.date(2024, 5, 1)
        with pytest.raises(ValidationError) as exc:
            Closure(day="2024-05-02")
        assert list(exc.value.messages) == ["day"]


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Rank(int, Enum):
    FIRST = 1
    SECOND = 2


class Signal(IntEnum):
    UNKNOWN = 0
    LOW = 1

    @classmethod
    def _missing_(cls, value):
        return cls.UNKNOWN


class Grade(Enum):
    GOOD = "good"
    UNKNOWN = "unknown"

    @classmethod
    def _missing_(cls, value):
        return cls.GOOD if value.lower() == "good" else cls.UNKNOWN


class TestChoicesReadTheTextThatThePlainFieldReads:
    @pytest.mark.parametrize(
        ("annotation", "choices", "text", "expected"),
        [
            (int, [1, 2], "2", 2),
            (int, [1, 2], "2.0", 2),
            (int | None, [1, 2], "2", 2),
            (float, [0.5, 1.5], "1.5", 1.5),
            (float, [0.5, 2.0], "2", 2.0),
            (bool, [True], "true", True),
            (Level, [Level.LOW, Level.HIGH], "2", Level.HIGH),
            (Rank, [Rank.FIRST, Rank.SECOND], "2", Rank.SECOND),
            (Signal, [Signal.UNKNOWN, Signal.LOW], "1", Signal.LOW),
            (Signal, [Signal.LOW], "1", Signal.LOW),
            (Signal, [Signal.UNKNOWN, Signal.LOW], "7", Signal.UNKNOWN),
            (Grade, [Grade.GOOD, Grade.UNKNOWN], "GOOD", Grade.GOOD),
            (UUID, [UUID(int=1)], UUID(int=1).hex, UUID(int=1)),
        ],
    )
    def test_the_source_and_its_projection_hold_the_declared_choice(
        self, test_domain, annotation, choices, text, expected
    ):
        plain, limited = self._aggregates(test_domain, annotation, choices)
        assert plain(value=text).value == expected

        for element_cls in (
            limited,
            _value_object_from_entity(limited, exclude={"id"}),
        ):
            value = element_cls(value=text).value

            assert value == expected
            assert type(value) is type(expected)

    @pytest.mark.parametrize(
        ("annotation", "choices", "text"),
        [
            (int, [1, 2], "3"),
            (int, [1, 2], "two"),
            (float, [0.5, 1.5], "2.5"),
            (float, [0.5, 1.5], "half"),
            (bool, [True], "false"),
            (bool, [True], "maybe"),
            (Level, [Level.LOW], "2"),
            (Level, [Level.LOW], "low"),
            # Python's ``UUID()`` reads this text, and a field without choices does not.
            (UUID, [UUID(int=1)], "-".join(["0000"] * 7 + ["0001"])),
        ],
    )
    def test_text_of_no_choice_raises_on_the_field(
        self, test_domain, annotation, choices, text
    ):
        _, limited = self._aggregates(test_domain, annotation, choices)

        for element_cls in (
            limited,
            _value_object_from_entity(limited, exclude={"id"}),
        ):
            with pytest.raises(ValidationError) as exc:
                element_cls(value=text)
            assert list(exc.value.messages) == ["value"]

    def test_none_never_reaches_the_missing_hook_of_an_enum(self, test_domain):
        plain, limited = self._aggregates(test_domain, Grade | None, list(Grade))
        limited_vo = _value_object_from_entity(limited, exclude={"id"})

        for element_cls in (plain, limited, limited_vo):
            assert element_cls(value=None).value is None

    def test_a_status_over_integers_still_refuses_text(self):
        class Ticket(ValueObject):
            level = FieldSpec(str, field_kind="status", choices=Level)

        assert Ticket(level=2).level == 2
        with pytest.raises(ValidationError) as exc:
            Ticket(level="2")
        assert list(exc.value.messages) == ["level"]

    @staticmethod
    def _aggregates(test_domain, annotation, choices):
        class Plain(Aggregate):
            value: annotation

        class Limited(Aggregate):
            value: annotation = field(choices=choices)

        test_domain.register(Plain)
        test_domain.register(Limited)
        test_domain.init(traverse=False)
        return Plain, Limited


class TestChoicesOnAStrictModel:
    """``choices`` keeps the strict check that the field makes without them."""

    @pytest.mark.parametrize(
        ("annotation", "choice", "text"),
        [
            (int, 2, "2"),
            (float, 2.5, "2.5"),
            (bool, True, "true"),
            (datetime.date, datetime.date(2024, 6, 1), "2024-06-01"),
            (datetime.timedelta, datetime.timedelta(hours=2), "PT2H"),
            (Decimal, Decimal("2.00"), "2.00"),
            (Level, Level.LOW, "1"),
        ],
    )
    def test_text_raises_with_and_without_choices(
        self, test_domain, annotation, choice, text
    ):
        with pytest.warns(RemovedInProtean021Warning):

            class Plain(Aggregate):
                model_config = ConfigDict(strict=True)
                value: annotation

        with pytest.warns(RemovedInProtean021Warning):

            class Limited(Aggregate):
                model_config = ConfigDict(strict=True)
                value: annotation = field(choices=[choice])

        test_domain.register(Plain)
        test_domain.register(Limited)
        test_domain.init(traverse=False)

        for element_cls in (Plain, Limited):
            with pytest.raises(ValidationError) as exc:
                element_cls(value=text)
            assert list(exc.value.messages) == ["value"]

            element = element_cls(value=choice)
            with pytest.raises(ValidationError) as exc:
                element.value = text
            assert list(exc.value.messages) == ["value"]
            assert element.value == choice

    @pytest.mark.parametrize(
        ("annotation", "choice"),
        [(UUID, UUID(int=1)), (Grade, next(iter(Grade))), (Level, Level.LOW)],
    )
    def test_a_repository_loads_a_uuid_and_an_enum_choice(
        self, test_domain, annotation, choice
    ):
        with pytest.warns(RemovedInProtean021Warning):

            class Limited(Aggregate):
                model_config = ConfigDict(strict=True)
                value: annotation = field(choices=[choice])

        test_domain.register(Limited)
        test_domain.init(traverse=False)
        limited = Limited(value=choice)
        repository = test_domain.repository_for(Limited)
        repository.add(limited)

        loaded = repository.get(limited.id).value
        assert loaded == choice
        assert type(loaded) is type(choice)


type OpeningTime = Annotated[
    datetime.time, field(choices=[datetime.time(9), datetime.time(11)])
]
type Holiday = Annotated[
    datetime.date,
    field(choices=[datetime.date(2024, 12, 25), datetime.date(2025, 1, 1)]),
]
type Shift = Annotated[
    datetime.timedelta,
    field(choices=[datetime.timedelta(hours=-1), datetime.timedelta(hours=2)]),
]
type Fare = Annotated[Decimal, field(choices=[Decimal("1.50"), Decimal("2.00")])]

ITEM_CHOICES = {
    "opens": (OpeningTime, [datetime.time(11), datetime.time(9)]),
    "days": (Holiday, [datetime.date(2025, 1, 1), datetime.date(2024, 12, 25)]),
    "shifts": (Shift, [datetime.timedelta(hours=2), datetime.timedelta(hours=-1)]),
    "fares": (Fare, [Decimal("2.00"), Decimal("1.50")]),
}
ITEM_FIELDS = {}
ITEM_VALUES = {}
for _name, (_item_type, _items) in ITEM_CHOICES.items():
    ITEM_FIELDS[f"{_name}_list"] = list[_item_type]
    ITEM_VALUES[f"{_name}_list"] = _items
    ITEM_FIELDS[f"{_name}_set"] = set[_item_type]
    ITEM_VALUES[f"{_name}_set"] = set(_items)
    ITEM_FIELDS[f"{_name}_dict"] = dict[str, _item_type]
    ITEM_VALUES[f"{_name}_dict"] = dict(zip("ab", _items, strict=True))


def _with_item_fields(base, name, **keywords):
    return type(
        name,
        (base,),
        {"__module__": __name__, "__annotations__": dict(ITEM_FIELDS)},
        **keywords,
    )


Branch = _with_item_fields(Aggregate, "Branch")
BranchTerms = _with_item_fields(ValueObject, "BranchTerms")
OpenBranch = _with_item_fields(Command, "OpenBranch", part_of=Branch)
BranchOpened = _with_item_fields(Event, "BranchOpened", part_of=Branch)


def _items_of(value):
    return list(value.values()) if isinstance(value, dict) else list(value)


class TestItemsOfASharedTypeWithChoices:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Branch)
        test_domain.register(BranchTerms)
        test_domain.register(OpenBranch)
        test_domain.register(BranchOpened)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("name", ITEM_FIELDS)
    @pytest.mark.parametrize(
        "element_cls", [Branch, BranchTerms, OpenBranch, BranchOpened]
    )
    def test_an_element_rebuilds_from_its_own_json(self, element_cls, name):
        payload = json.loads(json.dumps(element_cls(**ITEM_VALUES).to_dict()))
        assert all(type(item) is str for item in _items_of(payload[name]))

        # Only the field under test carries text, so each type fails alone.
        rebuilt = getattr(element_cls(**{**ITEM_VALUES, name: payload[name]}), name)

        assert rebuilt == ITEM_VALUES[name]
        expected_type = type(_items_of(ITEM_VALUES[name])[0])
        assert {type(item) for item in _items_of(rebuilt)} == {expected_type}

    def test_raise_accepts_an_event_with_choice_items(self):
        branch = Branch(**ITEM_VALUES)

        branch.raise_(BranchOpened(**ITEM_VALUES))

        [event] = branch._events
        assert {name: getattr(event, name) for name in ITEM_VALUES} == ITEM_VALUES

    @pytest.mark.parametrize(
        ("name", "value"),
        [("fares_list", ["2.0"]), ("fares_set", ["2.0"]), ("fares_dict", {"a": "2.0"})],
    )
    def test_another_text_of_the_value_gives_the_declared_choice(self, name, value):
        [item] = _items_of(getattr(Branch(**{**ITEM_VALUES, name: value}), name))

        assert str(item) == "2.00"

    @pytest.mark.parametrize(
        ("name", "text", "set_item"),
        [
            ("opens", "noon", "'noon'"),
            ("opens", "10:00:00", "datetime.time(10, 0)"),
            ("days", "June", "'June'"),
            ("days", "2024-07-01", "datetime.date(2024, 7, 1)"),
            ("shifts", "long", "'long'"),
            ("shifts", "PT3H", "datetime.timedelta(seconds=10800)"),
            ("fares", "cheap", "'cheap'"),
            ("fares", "3.00", "Decimal('3.00')"),
        ],
    )
    @pytest.mark.parametrize("container", ["list", "set", "dict"])
    def test_text_of_no_choice_raises_and_names_the_item(
        self, name, text, set_item, container
    ):
        field_name = f"{name}_{container}"
        value = {"a": text} if container == "dict" else [text]
        label = {"list": "item 0", "set": f"item {set_item}", "dict": "a"}[container]

        with pytest.raises(ValidationError) as exc:
            Branch(**{**ITEM_VALUES, field_name: value})

        assert list(exc.value.messages) == [field_name]
        [message] = exc.value.messages[field_name]
        assert label in message.split(": Input should be")[0]

    @pytest.mark.parametrize(
        ("name", "number"),
        [("opens", 39600), ("days", 1735689600), ("shifts", 7200)],
    )
    @pytest.mark.parametrize("container", ["list", "set", "dict"])
    def test_a_number_raises_on_the_field(self, name, number, container):
        field_name = f"{name}_{container}"
        value = {"a": number} if container == "dict" else [number]

        with pytest.raises(ValidationError) as exc:
            Branch(**{**ITEM_VALUES, field_name: value})

        assert list(exc.value.messages) == [field_name]


type StartsAt = Annotated[
    datetime.datetime,
    field(choices=[datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC)]),
]
type StartsAtOrNone = Annotated[
    datetime.datetime | None,
    field(choices=[datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC)]),
]


class TestDatetimeItemsOnAStrictModel:
    @pytest.mark.parametrize(
        "text",
        [
            "2025-01-01T00:00:00+00:00",
            "2025-01-01T00:00:00Z",
            "2025-01-01T00:00+00:00",
            "2025-01-01 00:00:00",
            "2025-01-01",
            "1735689600",
        ],
    )
    def test_items_read_text_with_and_without_choices(self, text):
        with pytest.warns(RemovedInProtean021Warning):

            class Plain(ValueObject):
                model_config = ConfigDict(strict=True)
                starts: set[datetime.datetime] = field(default_factory=set)
                by_name: dict[str, datetime.datetime] = field(default_factory=dict)
                optional: list[datetime.datetime | None] = field(default_factory=list)

        with pytest.warns(RemovedInProtean021Warning):

            class Limited(ValueObject):
                model_config = ConfigDict(strict=True)
                starts: set[StartsAt] = field(default_factory=set)
                by_name: dict[str, StartsAt] = field(default_factory=dict)
                optional: list[StartsAtOrNone] = field(default_factory=list)

        midnight = datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC)

        assert Limited(starts={text}).starts == {midnight}
        assert Limited(by_name={"a": text}).by_name == {"a": midnight}
        assert Limited(optional=[text, None]).optional == [midnight, None]
        assert Plain(starts={text}).starts == {midnight}
        assert Plain(by_name={"a": text}).by_name == {"a": midnight}
        assert Plain(optional=[text, None]).optional == [midnight, None]


NEW_YEAR = datetime.date(2025, 1, 1)


def _calendar(content_type, base=ValueObject, **namespace):
    return type(
        "Calendar",
        (base,),
        {
            "__module__": __name__,
            "items": _list_spec(content_type),
            **namespace,
        },
        **({"part_of": Slot} if base in (Command, Event) else {}),
    )


class TestItemsOfAListFieldSpecWithChoices:
    @pytest.mark.parametrize(
        ("content_type", "text", "expected"),
        [
            (_date_spec(choices=[NEW_YEAR]), "2025-01-01", NEW_YEAR),
            (
                FieldSpec(Decimal, choices=[Decimal("2.00")], required=True),
                "2.0",
                Decimal("2.00"),
            ),
            (FieldSpec(int, choices=[1, 2], required=True), "1", 1),
            (FieldSpec(int, choices=Level, required=True), "1", 1),
            (FieldSpec(float, choices=[0.5, 1.5], required=True), "1.5", 1.5),
            (FieldSpec(bool, choices=[True], required=True), "true", True),
            (
                FieldSpec(
                    datetime.datetime,
                    choices=[datetime.datetime(2025, 1, 1, 9)],
                    required=True,
                ),
                "2025-01-01T09:00:00+00:00",
                datetime.datetime(2025, 1, 1, 9, tzinfo=datetime.UTC),
            ),
        ],
        ids=["date", "decimal", "int", "int-enum", "float", "bool", "datetime"],
    )
    def test_an_item_reads_the_text_of_a_choice(self, content_type, text, expected):
        [item] = _calendar(content_type)(items=[text]).items

        assert item == expected
        assert type(item) is type(expected)
        assert str(item) == str(expected)

        nested = _calendar(_list_spec(content_type))(items=[[text], []])
        assert nested.items == [[expected], []]

    @pytest.mark.parametrize(
        "content_type",
        [_date_spec(choices=[NEW_YEAR]), _list_spec(_date_spec(choices=[NEW_YEAR]))],
        ids=["flat", "nested"],
    )
    @pytest.mark.parametrize("base", [Aggregate, ValueObject, Command, Event])
    def test_an_element_rebuilds_from_its_own_json(
        self, test_domain, base, content_type
    ):
        element_cls = _calendar(content_type, base)
        if base in (Command, Event):
            test_domain.register(Slot)
        test_domain.register(element_cls)
        test_domain.init(traverse=False)
        items = (
            [NEW_YEAR] if content_type.python_type is datetime.date else [[NEW_YEAR]]
        )
        payload = json.loads(json.dumps(element_cls(items=items).to_dict()))

        assert element_cls(items=payload["items"]).items == items

    def test_raise_accepts_an_event_with_choice_items(self, test_domain):
        event_cls = _calendar(_date_spec(choices=[NEW_YEAR]), Event)
        test_domain.register(Slot)
        test_domain.register(event_cls)
        test_domain.init(traverse=False)
        slot = Slot(**SLOT)

        slot.raise_(event_cls(items=[NEW_YEAR]))

        [event] = slot._events
        assert event.items == [NEW_YEAR]

    @pytest.mark.parametrize(
        "make_input",
        [tuple, set, lambda texts: (text for text in texts)],
        ids=["tuple", "set", "generator"],
    )
    def test_any_iterable_of_text_is_read(self, make_input):
        calendar = _calendar(_date_spec(choices=[NEW_YEAR]))
        assert calendar(items=make_input(["2025-01-01"])).items == [NEW_YEAR]

        nested = _calendar(_list_spec(_date_spec(choices=[NEW_YEAR])))
        assert nested(items=[make_input(["2025-01-01"])]).items == [[NEW_YEAR]]

    def test_a_list_three_levels_deep_rebuilds_from_its_own_json(self):
        content_type = _list_spec(_list_spec(_date_spec(choices=[NEW_YEAR])))
        calendar_cls = _calendar(content_type)
        payload = json.loads(json.dumps(calendar_cls(items=[[[NEW_YEAR]]]).to_dict()))
        assert payload["items"] == [[["2025-01-01"]]]

        assert calendar_cls(**payload).items == [[[NEW_YEAR]]]

    @pytest.mark.parametrize("nested", [False, True], ids=["flat", "nested"])
    def test_an_iterable_that_raises_gives_the_error_of_a_list_without_choices(
        self, nested
    ):
        def failing():
            yield "2025-01-01"
            raise OSError("connection lost")

        messages = []
        for item_type in (_date_spec(), _date_spec(choices=[NEW_YEAR])):
            content_type = _list_spec(item_type) if nested else item_type
            with pytest.raises(ValidationError) as exc:
                _calendar(content_type)(items=[failing()] if nested else failing())
            messages.append(exc.value.messages)

        assert messages[0] == messages[1]
        assert "connection lost" in messages[1]["items"][0]

    @pytest.mark.parametrize("nested", [False, True], ids=["flat", "nested"])
    @pytest.mark.parametrize(
        "value",
        ["2025-01-01", b"2025-01-01", {"2025-01-01": 1}, 20250101],
        ids=["str", "bytes", "dict", "int"],
    )
    def test_a_value_that_is_no_list_gives_the_error_of_a_list_without_choices(
        self, value, nested
    ):
        messages = []
        for item_type in (_date_spec(), _date_spec(choices=[NEW_YEAR])):
            content_type = _list_spec(item_type) if nested else item_type
            with pytest.raises(ValidationError) as exc:
                _calendar(content_type)(items=[value] if nested else value)
            messages.append(exc.value.messages)

        assert messages[0] == messages[1]
        assert "valid list" in messages[1]["items"][0]

    def test_a_generator_over_max_length_stops_as_a_list_without_choices(self):
        read_counts = []
        for item_type in (_date_spec(), _date_spec(choices=[NEW_YEAR])):
            calendar_cls = type(
                "Calendar",
                (ValueObject,),
                {
                    "__module__": __name__,
                    "items": _list_spec(item_type, max_length=2),
                },
            )
            texts = iter(["2025-01-01"] * 1000)
            with pytest.raises(ValidationError) as exc:
                calendar_cls(items=(text for text in texts))
            assert list(exc.value.messages) == ["items"]
            read_counts.append(1000 - len(list(texts)))

        assert read_counts[0] == read_counts[1] < 1000

    def test_assigning_a_list_of_text_holds_the_choices(self, test_domain):
        calendar_cls = _calendar(
            FieldSpec(Decimal, choices=[Decimal("2.00")], required=True), Aggregate
        )
        test_domain.register(calendar_cls)
        test_domain.init(traverse=False)
        calendar = calendar_cls()

        calendar.items = ["2.0"]

        assert [str(item) for item in calendar.items] == ["2.00"]

    @pytest.mark.parametrize("text", ["June", "2024-07-01"])
    def test_text_of_no_choice_raises_and_names_the_item(self, text):
        with pytest.raises(ValidationError) as exc:
            _calendar(_date_spec(choices=[NEW_YEAR]))(items=["2025-01-01", text])

        assert list(exc.value.messages) == ["items"]
        [message] = exc.value.messages["items"]
        assert message.startswith("item 1: ")

    @pytest.mark.parametrize(
        ("content_type", "value"),
        [
            (_date_spec(choices=[NEW_YEAR]), 1735689600),
            (FieldSpec(int, choices=[1, 2], required=True), True),
            (_status_spec(Level), "1"),
            (_list_spec(_status_spec(Level)), ["1"]),
        ],
        ids=["number-for-a-date", "bool-for-an-int", "status", "nested-status"],
    )
    def test_a_value_that_the_same_field_refuses_raises(self, content_type, value):
        with pytest.raises(ValidationError) as exc:
            _calendar(content_type)(items=[value])

        assert list(exc.value.messages) == ["items"]

    @pytest.mark.parametrize(
        ("python_type", "choice", "text"),
        [
            (datetime.date, NEW_YEAR, "2025-01-01"),
            (Decimal, Decimal("2.00"), "2.00"),
            (int, 1, "1"),
            (bool, True, "true"),
        ],
    )
    def test_a_strict_model_refuses_text_with_and_without_choices(
        self, python_type, choice, text
    ):
        for content_type in (
            FieldSpec(python_type, required=True),
            FieldSpec(python_type, choices=[choice], required=True),
        ):
            with pytest.warns(RemovedInProtean021Warning):
                calendar_cls = _calendar(
                    content_type, model_config=ConfigDict(strict=True)
                )

            assert calendar_cls(items=[choice]).items == [choice]
            for refused in ([text], (choice,)):
                with pytest.raises(ValidationError) as exc:
                    calendar_cls(items=refused)
                assert list(exc.value.messages) == ["items"]

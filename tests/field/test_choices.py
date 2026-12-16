import datetime
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Any, Literal, NewType

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import DateTime, Dict, Integer, List, Status, String, field


class StatusChoices(Enum):
    PENDING = "Pending"
    SUCCESS = "Success"
    ERROR = "Error"


class StatusVO(ValueObject):
    status: String(max_length=10, choices=StatusChoices)


class StatusVOWithListChoices(ValueObject):
    status: String(max_length=10, choices=["Pending", "Success", "Error"])


def test_choices_as_enum():
    vo = StatusVO(status="Pending")
    assert vo.status == "Pending"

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
            at = DateTime(choices=[datetime.datetime(2026, 1, 1, 9)])

        assert "at" in Meeting.__protean_field_meta__

    def test_a_legacy_string_over_an_integer_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                level = String(choices=Priority)

        message = str(exc.value)
        assert "`level`" in message
        assert "choice 1," in message

    def test_a_legacy_list_item_spec_over_an_integer_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                levels = List(content_type=String(choices=Priority))

        message = str(exc.value)
        assert "`levels`" in message
        assert "choice 1," in message

    def test_a_legacy_dict_value_spec_over_an_integer_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Task(Aggregate):
                levels = Dict(content_type=String(choices=["a", 1]))

        message = str(exc.value)
        assert "`levels`" in message
        assert "choice 1," in message

    def test_legacy_choices_from_a_generator_bound_the_value(self, test_domain):
        class Shirt(Aggregate):
            size = String(choices=(size for size in ["S", "M"]))

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert Shirt(size="M").size == "M"
        with pytest.raises(ValidationError) as exc:
            Shirt(size="X")
        assert list(exc.value.messages) == ["size"]

    def test_an_integer_field_over_an_integer_enum_builds(self):
        class Task(Aggregate):
            level = Integer(choices=Priority)

        assert "level" in Task.__protean_field_meta__

    def test_a_literal_of_mixed_types_builds(self, test_domain):
        class Badge(Aggregate):
            code: Literal["a", 1]

        test_domain.register(Badge)
        test_domain.init(traverse=False)

        assert Badge(code=1).code == 1

    def test_an_optional_field_accepts_none_outside_its_choices(self, test_domain):
        class Shirt(Aggregate):
            size: str | None = field(choices=["S", "M"])

        test_domain.register(Shirt)
        test_domain.init(traverse=False)

        assert Shirt(size=None).size is None

    def test_a_status_field_takes_enum_values_of_any_type(self, test_domain):
        class Task(Aggregate):
            priority = Status(Priority, default=Priority.LOW)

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
        ("annotation", "choices"),
        [
            (int | str, [1, "a"]),
            (Any, [1]),
            (Literal["a", "b"], ["a"]),
            (NewType("Code", str), ["a"]),
        ],
        ids=["union", "any", "literal", "newtype"],
    )
    def test_choices_on_a_type_no_value_has_raise(self, annotation, choices):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Coded",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"code": annotation},
                    "code": field(choices=choices),
                },
            )

        message = str(exc.value)
        assert "`code`" in message
        assert "no value has exactly this type" in message

    @pytest.mark.parametrize(
        "declaration",
        [List(content_type=String(), choices=["a"]), Dict(choices=["a"])],
        ids=["list", "dict"],
    )
    def test_legacy_choices_on_a_collection_name_an_enum_item_type(self, declaration):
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

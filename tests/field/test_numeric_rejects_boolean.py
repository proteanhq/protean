"""`float` and `int` fields, and lists of them, reject `True` and `False`.

Pydantic's lax mode turns a bool into ``1``/``0`` or ``1.0``/``0.0``, which
let a wrongly typed flag pass validation and get stored as a number. Every
other value the fields accepted before is still accepted.
"""

from collections import deque
from decimal import Decimal as PyDecimal
from typing import Literal

import pytest
from pydantic_core import PydanticCustomError

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field
from protean.fields.spec import _numeric_list_depth, _reject_bool, _reject_bool_each
from tests.field.list_specs import list_spec


class Reading(Aggregate):
    temperature: float | None = None
    count: int | None = None
    floats: list[float] = field(default_factory=list)
    ints: list[int] = field(default_factory=list)
    plain_ints: list[int] = field(default_factory=list)
    nested_ints = list_spec(list_spec(int))
    names: list[str] = field(default_factory=list)
    level: int | None = field(choices=[1, 2], default=None)
    int_choices = list_spec(FieldSpec(int, required=True, choices=[1, 2]))
    float_choices = list_spec(FieldSpec(float, required=True, choices=[1.0, 2.0]))
    price: PyDecimal | None = None
    active: bool | None = None
    samples: list["Sample"] = field(default_factory=list)


class Sample(Entity, part_of=Reading):
    temperature: float | None = None
    count: int | None = None


class Measure(ValueObject):
    temperature: float | None = None
    count: int | None = None


class RecordReading(Command, part_of=Reading):
    temperature: float | None = None
    count: int | None = None


class ReadingRecorded(Event, part_of=Reading):
    temperature: float | None = None
    count: int | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Reading)
    test_domain.register(Sample)
    test_domain.register(Measure)
    test_domain.register(RecordReading)
    test_domain.register(ReadingRecorded)
    test_domain.init(traverse=False)


BOOLEANS = [True, False]
SCALAR_FIELDS = ["temperature", "count"]


def _assert_rejected(exc_info: pytest.ExceptionInfo[ValidationError], field: str):
    assert field in exc_info.value.messages
    assert exc_info.value.messages[field]
    assert "boolean" in exc_info.value.messages[field][0]


class TestScalarFieldsRejectBoolean:
    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_aggregate_construction(self, field, flag):
        with pytest.raises(ValidationError) as exc_info:
            Reading(**{field: flag})
        _assert_rejected(exc_info, field)

    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_aggregate_attribute_assignment(self, field, flag):
        reading = Reading(temperature=1.5, count=1)
        with pytest.raises(ValidationError) as exc_info:
            setattr(reading, field, flag)
        _assert_rejected(exc_info, field)
        assert reading.temperature == 1.5
        assert reading.count == 1

    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_entity(self, field, flag):
        with pytest.raises(ValidationError) as exc_info:
            Sample(**{field: flag})
        _assert_rejected(exc_info, field)

    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_value_object(self, field, flag):
        with pytest.raises(ValidationError) as exc_info:
            Measure(**{field: flag})
        _assert_rejected(exc_info, field)

    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_command(self, field, flag):
        with pytest.raises(ValidationError) as exc_info:
            RecordReading(**{field: flag})
        _assert_rejected(exc_info, field)

    @pytest.mark.parametrize("flag", BOOLEANS)
    @pytest.mark.parametrize("field", SCALAR_FIELDS)
    def test_event(self, field, flag):
        with pytest.raises(ValidationError) as exc_info:
            ReadingRecorded(**{field: flag})
        _assert_rejected(exc_info, field)

    def test_integer_with_choices(self):
        with pytest.raises(ValidationError) as exc_info:
            Reading(level=True)
        _assert_rejected(exc_info, "level")


class TestListFieldsRejectBoolean:
    @pytest.mark.parametrize("value", [[True], [1, True], [False, 2]])
    @pytest.mark.parametrize("field", ["floats", "ints", "plain_ints"])
    def test_list_with_a_boolean_element(self, field, value):
        with pytest.raises(ValidationError) as exc_info:
            Reading(**{field: value})
        _assert_rejected(exc_info, field)

    def test_nested_list_with_a_boolean_element(self):
        with pytest.raises(ValidationError) as exc_info:
            Reading(nested_ints=[[1, 2], [3, True]])
        _assert_rejected(exc_info, "nested_ints")

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param({True, 2}, id="set"),
            pytest.param(frozenset({True}), id="frozenset"),
            pytest.param(deque([2, True]), id="deque"),
            pytest.param({True: "a"}.keys(), id="dict-keys"),
            pytest.param({"a": True}.values(), id="dict-values"),
            pytest.param("generator", id="generator"),
        ],
    )
    @pytest.mark.parametrize("field", ["floats", "ints"])
    def test_other_iterables_with_a_boolean_element(self, field, value):
        if value == "generator":
            value = (item for item in [2, True])
        with pytest.raises(ValidationError) as exc_info:
            Reading(**{field: value})
        _assert_rejected(exc_info, field)

    @pytest.mark.parametrize(
        "inner",
        [
            pytest.param(lambda: {True}, id="set"),
            pytest.param(lambda: deque([True]), id="deque"),
            pytest.param(lambda: (item for item in [True]), id="generator"),
        ],
    )
    def test_nested_iterable_with_a_boolean_element(self, inner):
        with pytest.raises(ValidationError) as exc_info:
            Reading(nested_ints=[[1], inner()])
        _assert_rejected(exc_info, "nested_ints")

    @pytest.mark.parametrize("field", ["int_choices", "float_choices"])
    def test_list_of_choices_with_a_boolean_element(self, field):
        with pytest.raises(ValidationError) as exc_info:
            Reading(**{field: [True]})
        _assert_rejected(exc_info, field)

    def test_set_assignment_with_a_boolean_element(self):
        reading = Reading(ints=[1])
        with pytest.raises(ValidationError) as exc_info:
            reading.ints = {True}
        _assert_rejected(exc_info, "ints")
        assert reading.ints == [1]

    def test_list_nested_deeper_than_declared_is_reported_as_not_a_number(self):
        with pytest.raises(ValidationError) as exc_info:
            Reading(ints=[[True]])
        assert exc_info.value.messages["ints"] == [
            "item 0: Input should be a valid integer"
        ]

    def test_list_assignment_with_a_boolean_element(self):
        reading = Reading(ints=[1])
        with pytest.raises(ValidationError) as exc_info:
            reading.ints = [2, True]
        _assert_rejected(exc_info, "ints")
        assert reading.ints == [1]

    def test_non_list_value_is_reported_as_not_a_list(self):
        with pytest.raises(ValidationError) as exc_info:
            Reading(ints=True)
        assert exc_info.value.messages["ints"] == ["Input should be a valid list"]

    def test_string_list_is_unchanged(self):
        with pytest.raises(ValidationError) as exc_info:
            Reading(names=[True])
        assert exc_info.value.messages["names"] == [
            "item 0: Input should be a valid string"
        ]


class TestAcceptedValuesAreUnchanged:
    def test_float_accepts_int_float_and_numeric_string(self):
        assert Reading(temperature=10).temperature == 10.0
        assert Reading(temperature=12.5).temperature == 12.5
        assert Reading(temperature="12.5").temperature == 12.5

    def test_integer_accepts_int_and_numeric_string(self):
        assert Reading(count=10).count == 10
        assert Reading(count="10").count == 10

    def test_numeric_lists_accept_numbers(self):
        reading = Reading(
            ints=[1, 2], floats=[1, 2.5], plain_ints=[0, 1], nested_ints=[[0], [1]]
        )
        assert reading.ints == [1, 2]
        assert reading.floats == [1.0, 2.5]
        assert reading.plain_ints == [0, 1]
        assert reading.nested_ints == [[0], [1]]

    def test_numeric_lists_accept_other_iterables_of_numbers(self):
        reading = Reading(
            ints={2},
            floats=(item for item in [1, 2.5]),
            nested_ints=[deque([0]), (item for item in [1])],
        )
        assert reading.ints == [2]
        assert reading.floats == [1.0, 2.5]
        assert reading.nested_ints == [[0], [1]]

    def test_lists_of_choices_accept_a_choice(self):
        reading = Reading(int_choices=[1, 2], float_choices=[2.0])
        assert reading.int_choices == [1, 2]
        assert reading.float_choices == [2.0]

    def test_optional_fields_accept_none(self):
        reading = Reading(temperature=None, count=None)
        assert reading.temperature is None
        assert reading.count is None

    def test_integer_with_choices_accepts_a_choice(self):
        assert Reading(level=2).level == 2

    def test_boolean_still_accepts_a_boolean(self):
        assert Reading(active=True).active is True
        assert Reading(active=False).active is False

    def test_decimal_is_unchanged(self):
        assert Reading(price="1.5").price == PyDecimal("1.5")
        with pytest.raises(ValidationError) as exc_info:
            Reading(price=True)
        assert exc_info.value.messages["price"] == [
            "Decimal input should be an integer, float, string or Decimal object"
        ]


class TestValidatorHelpers:
    @pytest.mark.parametrize("value", [0, 1, 1.5, "1", None])
    def test_reject_bool_returns_non_boolean_unchanged(self, value):
        assert _reject_bool(value) == value

    @pytest.mark.parametrize("value", [None, "abc", 5, {"a": True}])
    def test_reject_bool_each_leaves_non_list_input_alone(self, value):
        assert _reject_bool_each(value) == value

    def test_reject_bool_each_checks_tuples(self):
        with pytest.raises(PydanticCustomError, match="boolean"):
            _reject_bool_each((1, (2, True)), depth=2)

    def test_reject_bool_each_returns_a_consumed_iterator_as_a_list(self):
        assert _reject_bool_each(item for item in [1, 2]) == [1, 2]

    def test_reject_bool_each_keeps_a_nested_value_with_no_iterator(self):
        value = [[1], {2}]
        assert _reject_bool_each(value, depth=2) is value

    def test_reject_bool_each_stops_at_the_declared_depth(self):
        value = [[True]]
        assert _reject_bool_each(value) is value


class TestNumericListDepth:
    @pytest.mark.parametrize(
        "tp, depth",
        [
            (list[int], 1),
            (list[float], 1),
            (list[list[int]], 2),
            (list[Literal[1, 2]], 1),
            (list[Literal[1.0, 2.0]], 1),
            (list[str], 0),
            (list[Literal["a"]], 0),
            (list[Literal[True]], 0),
            (list[list[str]], 0),
            (int, 0),
        ],
    )
    def test_numeric_list_depth(self, tp, depth):
        assert _numeric_list_depth(tp) == depth

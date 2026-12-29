"""Field types, tested through value objects and aggregates.

A FieldSpec only carries configuration. Validation runs when a domain object is
created.
"""

import enum
from datetime import UTC, date, datetime
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Auto, Float, Integer, String, Text, field


class StringStatusChoices(enum.Enum):
    PENDING = "Pending"
    SUCCESS = "Success"
    ERROR = "Error"


class IntegerStatusChoices(enum.Enum):
    PENDING = 0
    SUCCESS = 1
    ERROR = 2


class NameVO(ValueObject):
    name: str | None = field(max_length=10, default=None)


class PriceVO(ValueObject):
    price: str | None = field(max_length=10, default=None)


class NameWithMinLength(ValueObject):
    name: str | None = field(min_length=5, max_length=10, default=None)


class NameWithMaxLengthFive(ValueObject):
    name: str | None = field(max_length=5, default=None)


class StringStatusVO(ValueObject):
    status: StringStatusChoices | None = None


class AgeVO(ValueObject):
    age: int | None = None


class AgeWithMinValue(ValueObject):
    age: int | None = field(min_value=5, default=None)


class AgeWithMaxValue(ValueObject):
    age: int | None = field(max_value=5, default=None)


class IntegerStatusVO(ValueObject):
    status: IntegerStatusChoices | None = None


class ScoreVO(ValueObject):
    score: float | None = None


class ScoreWithMinValue(ValueObject):
    score: float | None = field(min_value=5.4, default=None)


class ScoreWithMaxValue(ValueObject):
    score: float | None = field(max_value=5.5, default=None)


class PercentageWithMinValue(ValueObject):
    percentage: float | None = field(min_value=0.0, default=None)


class PercentageWithMaxValue(ValueObject):
    percentage: float | None = field(max_value=100.0, default=None)


class MarriedVO(ValueObject):
    married: bool | None = None


class Youth(Aggregate):
    name: str | None = field(max_length=50, default=None)
    married: bool = False


class Adult(Aggregate):
    name: str | None = field(max_length=50, default=None)
    married: bool = True


class TagsVO(ValueObject):
    tags: list[Any] = field(default_factory=list)


class NumbersVO(ValueObject):
    numbers: list[int] = field(default_factory=list)


class StatusListVO(ValueObject):
    status: list[StringStatusChoices] = field(default_factory=list)


class AddInfoVO(ValueObject):
    add_info: dict[str, Any] | list[Any] = field(default_factory=dict)


class BirthdayVO(ValueObject):
    birthday: date | None = None


class CreatedAtVO(ValueObject):
    created_at: datetime | None = None


class AddressVO(ValueObject):
    address: str | None = None


class TestStringField:
    def test_init(self):
        name = String(max_length=10)
        assert name is not None

    def test_returns_none_as_it_is(self):
        vo = NameVO(name=None)
        assert vo.name is None

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            NameVO(name=1)

    def test_float_rejected_by_string_field(self):
        """Pydantic v2 type-checks string fields strictly and never coerces 999.99 to "999.99"."""
        with pytest.raises(ValidationError) as exc:
            PriceVO(price=999.99)

        assert "price" in exc.value.messages

    def test_min_length(self):
        with pytest.raises(ValidationError):
            NameWithMinLength(name="Dum")

    def test_max_length(self):
        with pytest.raises(ValidationError):
            NameWithMaxLengthFive(name="Dummy Dummy")

    def test_choice(self):
        """The field holds the Enum member."""
        vo = StringStatusVO(status="Pending")
        assert vo.status is StringStatusChoices.PENDING

        with pytest.raises(ValidationError):
            StringStatusVO(status="Failure")


class TestIntegerField:
    def test_init(self):
        age = Integer()
        assert age is not None

    def test_various_input_values(self):
        vo = AgeVO(age=12)
        assert vo.age == 12

        vo = AgeVO(age="12")
        assert vo.age == 12

        vo = AgeVO(age=None)
        assert vo.age is None

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            AgeVO(age="x")

    def test_min_value(self):
        with pytest.raises(ValidationError):
            AgeWithMinValue(age=3)

    def test_max_value(self):
        with pytest.raises(ValidationError):
            AgeWithMaxValue(age=6)

    def test_choice(self):
        """The field holds the Enum member."""
        vo = IntegerStatusVO(status=0)
        assert vo.status is IntegerStatusChoices.PENDING

        with pytest.raises(ValidationError):
            IntegerStatusVO(status=4)


class TestFloatField:
    def test_init(self):
        score = Float()
        assert score is not None

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            ScoreVO(score="x")

    def test_min_value(self):
        with pytest.raises(ValidationError):
            ScoreWithMinValue(score=5.3)

    def test_max_value(self):
        with pytest.raises(ValidationError):
            ScoreWithMaxValue(score=5.6)

    def test_min_value_error_message_format(self):
        """FieldSpec maps min_value to Pydantic's `ge` constraint, so Pydantic writes the message."""
        with pytest.raises(ValidationError) as exc:
            PercentageWithMinValue(percentage=-10.0)

        assert "Input should be greater than or equal to 0" in str(exc.value)

    def test_max_value_error_message_format(self):
        """FieldSpec maps max_value to Pydantic's `le` constraint, so Pydantic writes the message."""
        with pytest.raises(ValidationError) as exc:
            PercentageWithMaxValue(percentage=150.0)

        assert "Input should be less than or equal to 100" in str(exc.value)


class TestBooleanField:
    def test_init(self):
        vo = MarriedVO(married=True)
        assert vo.married is True

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            MarriedVO(married="x")

    def test_default_value(self, test_domain):
        test_domain.register(Youth)
        test_domain.register(Adult)
        test_domain.init(traverse=False)

        youth = Youth(name="Baby Doe")
        adult = Adult(name="John Doe")

        assert youth.married is False
        assert adult.married is True


class TestListField:
    def test_init(self):
        vo = TagsVO(tags=["x", "y", "z"])
        assert vo.tags == ["x", "y", "z"]

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            NumbersVO(numbers="x")

    def test_choice(self):
        """Each item is the Enum member."""
        vo = StatusListVO(status=["Pending"])
        assert vo.status == [StringStatusChoices.PENDING]

        with pytest.raises(ValidationError):
            StatusListVO(status=["Pending", "Failure"])


class TestDictField:
    def test_init(self):
        vo = AddInfoVO(add_info={"available": "weekdays"})
        assert vo.add_info == {"available": "weekdays"}

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            AddInfoVO(add_info="x")


class TestAutoField:
    def test_init(self):
        add_info = Auto()
        assert add_info is not None

    def test_that_auto_fields_that_are_identifiers_are_set_correctly(self):
        message_id = Auto(identifier=True)
        assert message_id.identifier is True


class TestDateField:
    def test_init(self):
        vo = BirthdayVO(birthday=datetime.now().date())
        assert vo.birthday == datetime.now().date()

    def test_type_casting(self):
        expected = datetime(2018, 3, 16).date()
        vo = BirthdayVO(birthday="2018-03-16")
        assert vo.birthday == expected

        with pytest.raises(ValidationError):
            BirthdayVO(birthday="15 Marchs")

    def test_null_values(self):
        vo = BirthdayVO(birthday=None)
        assert vo.birthday is None


class TestDateTimeField:
    def test_init(self):
        value = datetime.now(UTC)
        vo = CreatedAtVO(created_at=value)
        assert vo.created_at == value

    def test_type_casting(self):
        vo = CreatedAtVO(created_at="2018-03-16")
        assert vo.created_at == datetime(2018, 3, 16, tzinfo=UTC)

        vo = CreatedAtVO(created_at="2018-03-16T10:23:32")
        assert vo.created_at == datetime(2018, 3, 16, 10, 23, 32, tzinfo=UTC)

    def test_null_values(self):
        vo = CreatedAtVO(created_at=None)
        assert vo.created_at is None


class TestTextField:
    def test_init(self):
        address = Text()
        assert address is not None

    def test_type_validation(self):
        vo = AddressVO(address="My home address")
        assert vo.address == "My home address"

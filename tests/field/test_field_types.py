"""Field types, tested through value objects and aggregates.

A FieldSpec only carries configuration. Validation runs when a domain object is
created.
"""

import enum
from datetime import UTC, datetime

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Dict,
    Float,
    Integer,
    List,
    String,
    Text,
)


class StringStatusChoices(enum.Enum):
    PENDING = "Pending"
    SUCCESS = "Success"
    ERROR = "Error"


class IntegerStatusChoices(enum.Enum):
    PENDING = 0
    SUCCESS = 1
    ERROR = 2


class NameVO(ValueObject):
    name = String(max_length=10)


class PriceVO(ValueObject):
    price = String(max_length=10)


class NameWithMinLength(ValueObject):
    name = String(min_length=5, max_length=10)


class NameWithMaxLengthFive(ValueObject):
    name = String(max_length=5)


class StringStatusVO(ValueObject):
    status = String(max_length=10, choices=StringStatusChoices)


class AgeVO(ValueObject):
    age = Integer()


class AgeWithMinValue(ValueObject):
    age = Integer(min_value=5)


class AgeWithMaxValue(ValueObject):
    age = Integer(max_value=5)


class IntegerStatusVO(ValueObject):
    status = Integer(choices=IntegerStatusChoices)


class ScoreVO(ValueObject):
    score = Float()


class ScoreWithMinValue(ValueObject):
    score = Float(min_value=5.4)


class ScoreWithMaxValue(ValueObject):
    score = Float(max_value=5.5)


class PercentageWithMinValue(ValueObject):
    percentage = Float(min_value=0.0)


class PercentageWithMaxValue(ValueObject):
    percentage = Float(max_value=100.0)


class MarriedVO(ValueObject):
    married = Boolean()


class Youth(Aggregate):
    name = String(max_length=50)
    married = Boolean(default=False)


class Adult(Aggregate):
    name = String(max_length=50)
    married = Boolean(default=True)


class TagsVO(ValueObject):
    tags = List()


class NumbersVO(ValueObject):
    numbers = List(content_type=Integer)


class StatusListVO(ValueObject):
    status = List(content_type=String(max_length=10, choices=StringStatusChoices))


class AddInfoVO(ValueObject):
    add_info = Dict()


class BirthdayVO(ValueObject):
    birthday = Date()


class CreatedAtVO(ValueObject):
    created_at = DateTime()


class AddressVO(ValueObject):
    address = Text()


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
        vo = StringStatusVO(status="Pending")
        assert vo.status == "Pending"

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
        vo = IntegerStatusVO(status=0)
        assert vo.status == 0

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
        vo = StatusListVO(status=["Pending"])
        assert vo.status == ["Pending"]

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

    def test_auto_field_metadata(self):
        auto_field = Auto(increment=True)
        assert auto_field._increment is True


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

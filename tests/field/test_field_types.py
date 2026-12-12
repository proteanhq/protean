"""Field types, tested through value objects and aggregates.

A FieldSpec only carries configuration. Validation runs when a domain object is
created.
"""

import enum
from datetime import UTC, datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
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


class TestStringField:
    def test_init(self):
        name = String(max_length=10)
        assert name is not None

    def test_returns_none_as_it_is(self):
        class VO(BaseValueObject):
            name = String(max_length=10)

        vo = VO(name=None)
        assert vo.name is None

    def test_type_validation(self):
        class VO(BaseValueObject):
            name = String(max_length=10)

        with pytest.raises(ValidationError):
            VO(name=1)

    def test_float_rejected_by_string_field(self):
        """Pydantic v2 type-checks string fields strictly and never coerces 999.99 to "999.99"."""

        class VO(BaseValueObject):
            price = String(max_length=10)

        with pytest.raises(ValidationError) as exc:
            VO(price=999.99)

        assert "price" in exc.value.messages

    def test_min_length(self):
        class VO(BaseValueObject):
            name = String(min_length=5, max_length=10)

        with pytest.raises(ValidationError):
            VO(name="Dum")

    def test_max_length(self):
        class VO(BaseValueObject):
            name = String(max_length=5)

        with pytest.raises(ValidationError):
            VO(name="Dummy Dummy")

    def test_choice(self):
        class StatusChoices(enum.Enum):
            PENDING = "Pending"
            SUCCESS = "Success"
            ERROR = "Error"

        class VO(BaseValueObject):
            status = String(max_length=10, choices=StatusChoices)

        vo = VO(status="Pending")
        assert vo.status == "Pending"

        with pytest.raises(ValidationError):
            VO(status="Failure")


class TestIntegerField:
    def test_init(self):
        age = Integer()
        assert age is not None

    def test_various_input_values(self):
        class VO(BaseValueObject):
            age = Integer()

        vo = VO(age=12)
        assert vo.age == 12

        vo = VO(age="12")
        assert vo.age == 12

        vo = VO(age=None)
        assert vo.age is None

    def test_type_validation(self):
        class VO(BaseValueObject):
            age = Integer()

        with pytest.raises(ValidationError):
            VO(age="x")

    def test_min_value(self):
        class VO(BaseValueObject):
            age = Integer(min_value=5)

        with pytest.raises(ValidationError):
            VO(age=3)

    def test_max_value(self):
        class VO(BaseValueObject):
            age = Integer(max_value=5)

        with pytest.raises(ValidationError):
            VO(age=6)

    def test_choice(self):
        class StatusChoices(enum.Enum):
            PENDING = 0
            SUCCESS = 1
            ERROR = 2

        class VO(BaseValueObject):
            status = Integer(choices=StatusChoices)

        vo = VO(status=0)
        assert vo.status == 0

        with pytest.raises(ValidationError):
            VO(status=4)


class TestFloatField:
    def test_init(self):
        score = Float()
        assert score is not None

    def test_type_validation(self):
        class VO(BaseValueObject):
            score = Float()

        with pytest.raises(ValidationError):
            VO(score="x")

    def test_min_value(self):
        class VO(BaseValueObject):
            score = Float(min_value=5.4)

        with pytest.raises(ValidationError):
            VO(score=5.3)

    def test_max_value(self):
        class VO(BaseValueObject):
            score = Float(max_value=5.5)

        with pytest.raises(ValidationError):
            VO(score=5.6)

    def test_min_value_error_message_format(self):
        """FieldSpec maps min_value to Pydantic's `ge` constraint, so Pydantic writes the message."""

        class VO(BaseValueObject):
            percentage = Float(min_value=0.0)

        with pytest.raises(ValidationError) as exc:
            VO(percentage=-10.0)

        assert "Input should be greater than or equal to 0" in str(exc.value)

    def test_max_value_error_message_format(self):
        """FieldSpec maps max_value to Pydantic's `le` constraint, so Pydantic writes the message."""

        class VO(BaseValueObject):
            percentage = Float(max_value=100.0)

        with pytest.raises(ValidationError) as exc:
            VO(percentage=150.0)

        assert "Input should be less than or equal to 100" in str(exc.value)


class TestBooleanField:
    def test_init(self):
        class VO(BaseValueObject):
            married = Boolean()

        vo = VO(married=True)
        assert vo.married is True

    def test_type_validation(self):
        class VO(BaseValueObject):
            married = Boolean()

        with pytest.raises(ValidationError):
            VO(married="x")

    def test_default_value(self, test_domain):
        class Youth(BaseAggregate):
            name = String(max_length=50)
            married = Boolean(default=False)

        class Adult(BaseAggregate):
            name = String(max_length=50)
            married = Boolean(default=True)

        test_domain.register(Youth)
        test_domain.register(Adult)
        test_domain.init(traverse=False)

        youth = Youth(name="Baby Doe")
        adult = Adult(name="John Doe")

        assert youth.married is False
        assert adult.married is True


class TestListField:
    def test_init(self):
        class VO(BaseValueObject):
            tags = List()

        vo = VO(tags=["x", "y", "z"])
        assert vo.tags == ["x", "y", "z"]

    def test_type_validation(self):
        class VO(BaseValueObject):
            numbers = List(content_type=Integer)

        with pytest.raises(ValidationError):
            VO(numbers="x")

    def test_choice(self):
        class StatusChoices(enum.Enum):
            PENDING = "Pending"
            SUCCESS = "Success"
            ERROR = "Error"

        class VO(BaseValueObject):
            status = List(content_type=String(max_length=10, choices=StatusChoices))

        vo = VO(status=["Pending"])
        assert vo.status == ["Pending"]

        with pytest.raises(ValidationError):
            VO(status=["Pending", "Failure"])


class TestDictField:
    def test_init(self):
        class VO(BaseValueObject):
            add_info = Dict()

        vo = VO(add_info={"available": "weekdays"})
        assert vo.add_info == {"available": "weekdays"}

    def test_type_validation(self):
        class VO(BaseValueObject):
            add_info = Dict()

        with pytest.raises(ValidationError):
            VO(add_info="x")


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
        class VO(BaseValueObject):
            birthday = Date()

        vo = VO(birthday=datetime.now().date())
        assert vo.birthday == datetime.now().date()

    def test_type_casting(self):
        class VO(BaseValueObject):
            birthday = Date()

        expected = datetime(2018, 3, 16).date()
        vo = VO(birthday="2018-03-16")
        assert vo.birthday == expected

        with pytest.raises(ValidationError):
            VO(birthday="15 Marchs")

    def test_null_values(self):
        class VO(BaseValueObject):
            birthday = Date()

        vo = VO(birthday=None)
        assert vo.birthday is None


class TestDateTimeField:
    def test_init(self):
        class VO(BaseValueObject):
            created_at = DateTime()

        value = datetime.now(UTC)
        vo = VO(created_at=value)
        assert vo.created_at == value

    def test_type_casting(self):
        class VO(BaseValueObject):
            created_at = DateTime()

        vo = VO(created_at="2018-03-16")
        assert vo.created_at == datetime(2018, 3, 16, tzinfo=UTC)

        vo = VO(created_at="2018-03-16T10:23:32")
        assert vo.created_at == datetime(2018, 3, 16, 10, 23, 32, tzinfo=UTC)

    def test_null_values(self):
        class VO(BaseValueObject):
            created_at = DateTime()

        vo = VO(created_at=None)
        assert vo.created_at is None


class TestTextField:
    def test_init(self):
        address = Text()
        assert address is not None

    def test_type_validation(self):
        class VO(BaseValueObject):
            address = Text()

        vo = VO(address="My home address")
        assert vo.address == "My home address"

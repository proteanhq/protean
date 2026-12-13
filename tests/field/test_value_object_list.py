import datetime
import warnings

import pytest

from protean._deprecation import ProteanDeprecationWarning
from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import ValueObject


class TestValueObjectListInit:
    def test_unsupported_content_type_raises_error(self):
        class Dummy:
            pass

        with pytest.raises(ValidationError) as exc_info:
            ValueObjectList(content_type=Dummy)
        assert "content_type" in exc_info.value.messages

    def test_supported_primitive_content_types(self):
        for ct in (bool, datetime.date, datetime.datetime, float, int, str, dict):
            field = ValueObjectList(content_type=ct)
            assert field.content_type is ct

    def test_value_object_content_type(self):
        class Inner(BaseValueObject):
            name: str | None = None

        vo = ValueObject(value_object_cls=Inner)
        field = ValueObjectList(content_type=vo)
        assert field.content_type is vo

    def test_pickled_is_live_and_not_deprecated(self):
        """The SQLAlchemy PickleType mapping reads this field's ``pickled`` flag.

        List's ``pickled`` kwarg has no effect.
        """

        class Inner(BaseValueObject):
            name: str | None = None

        vo = ValueObject(value_object_cls=Inner)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            field = ValueObjectList(content_type=vo, pickled=True)

        assert field.pickled is True
        assert not [
            w for w in caught if issubclass(w.category, ProteanDeprecationWarning)
        ]


class TestValueObjectListCastToType:
    def test_non_list_value_fails(self):
        field = ValueObjectList(content_type=str)
        with pytest.raises(ValidationError):
            field._cast_to_type("not a list")

    def test_value_object_content_type_cast(self):
        class Inner(BaseValueObject):
            name: str | None = None

        vo = ValueObject(value_object_cls=Inner)
        field = ValueObjectList(content_type=vo)
        result = field._cast_to_type([{"name": "Alice"}, {"name": "Bob"}])
        assert len(result) == 2
        assert result[0].name == "Alice"
        assert result[1].name == "Bob"

    def test_value_object_content_type_invalid_data(self):
        class Inner(BaseValueObject):
            name: str

        vo = ValueObject(value_object_cls=Inner)
        field = ValueObjectList(content_type=vo)
        with pytest.raises(ValidationError):
            field._cast_to_type(["not a valid vo input"])

    def test_primitive_content_type_cast(self):
        field = ValueObjectList(content_type=int)
        result = field._cast_to_type([1, 2, 3])
        assert result == [1, 2, 3]

    def test_primitive_content_type_cast_coerces(self):
        field = ValueObjectList(content_type=int)
        result = field._cast_to_type(["1", "2", "3"])
        assert result == [1, 2, 3]

    def test_primitive_content_type_invalid_data(self):
        field = ValueObjectList(content_type=int)
        with pytest.raises(ValidationError):
            field._cast_to_type(["not_a_number"])


class TestValueObjectListAsDict:
    def test_as_dict_with_value_object_content(self):
        class Inner(BaseValueObject):
            name: str | None = None

        vo = ValueObject(value_object_cls=Inner)
        field = ValueObjectList(content_type=vo)
        items = [Inner(name="Alice"), Inner(name="Bob")]
        result = field.as_dict(items)
        assert result == [{"name": "Alice"}, {"name": "Bob"}]

    def test_as_dict_with_datetime_content(self):
        field = ValueObjectList(content_type=datetime.datetime)
        dt1 = datetime.datetime(2024, 1, 1, 12, 0)
        dt2 = datetime.datetime(2024, 6, 15, 18, 30)
        result = field.as_dict([dt1, dt2])
        assert result == [str(dt1), str(dt2)]

    def test_as_dict_with_date_content(self):
        field = ValueObjectList(content_type=datetime.date)
        d1 = datetime.date(2024, 1, 1)
        d2 = datetime.date(2024, 6, 15)
        result = field.as_dict([d1, d2])
        assert result == [str(d1), str(d2)]

    def test_as_dict_with_none_in_datetime_list(self):
        field = ValueObjectList(content_type=datetime.datetime)
        result = field.as_dict([None])
        assert result == [None]

    def test_as_dict_with_primitive_content(self):
        field = ValueObjectList(content_type=str)
        result = field.as_dict(["hello", "world"])
        assert result == ["hello", "world"]

    def test_as_dict_with_int_content(self):
        field = ValueObjectList(content_type=int)
        result = field.as_dict([1, 2, 3])
        assert result == [1, 2, 3]

import datetime
import typing
import uuid
from enum import Enum
from typing import Annotated
from unittest.mock import MagicMock

import pytest

from protean.exceptions import ValidationError
from protean.fields.resolved import (
    ResolvedField,
    convert_pydantic_errors,
    holds_one_str,
    is_list_or_set_field,
)


class TestResolvedFieldNonDictExtra:
    def test_non_dict_json_schema_extra_sets_defaults(self):
        field_info = MagicMock()
        field_info.json_schema_extra = lambda x: x
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("test_field", field_info, str)
        assert rf.identifier is False
        assert rf.referenced_as is None
        assert rf.unique is False
        assert rf.increment is False
        assert rf.sanitize is False
        assert rf.field_kind == "standard"
        assert rf._validators == []
        assert rf._error_messages == {}
        assert rf.renamed_from is None


class TestResolvedFieldNoneFieldInfo:
    def test_none_field_info_defaults(self):
        rf = ResolvedField("test", None, str)
        assert rf.description is None
        assert rf.identifier is False
        assert rf.referenced_as is None
        assert rf.unique is False
        assert rf.increment is False
        assert rf.required is False
        assert rf.default is None


class TestResolvedFieldConstraints:
    def test_le_constraint(self):
        from annotated_types import Le

        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = [Le(le=100)]

        rf = ResolvedField("price", field_info, float)
        assert rf.max_value == 100

    def test_lt_constraint(self):
        from annotated_types import Lt

        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = [Lt(lt=10)]

        rf = ResolvedField("score", field_info, int)
        assert rf.less_than == 10
        assert rf.max_value is None
        assert rf.min_value is None

    def test_ge_constraint(self):
        from annotated_types import Ge

        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = [Ge(ge=0)]

        rf = ResolvedField("count", field_info, int)
        assert rf.min_value == 0

    def test_gt_constraint(self):
        from annotated_types import Gt

        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = [Gt(gt=0)]

        rf = ResolvedField("positive", field_info, int)
        assert rf.greater_than == 0
        assert rf.min_value is None
        assert rf.max_value is None

    def test_no_metadata(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("name", field_info, str)
        assert rf.max_length is None
        assert rf.min_value is None
        assert rf.max_value is None


class TestResolvedFieldContentType:
    def test_content_type_with_list_int(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("items", field_info, list[int])
        assert rf.content_type is int

    def test_content_type_with_optional_list(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("items", field_info, list[str] | None)
        assert rf.content_type is str

    def test_content_type_with_union_list_none(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("items", field_info, list[str] | None)
        assert rf.content_type is str

    def test_content_type_non_list_returns_none(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("name", field_info, str)
        assert rf.content_type is None

    def test_content_type_bare_list_returns_none(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("items", field_info, list)
        assert rf.content_type is None

    def test_content_type_typing_list_without_item_returns_none(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("items", field_info, typing.List)  # noqa: UP006
        assert rf.content_type is None


class TestResolvedFieldPickled:
    def test_pickled_always_false(self):
        rf = ResolvedField("test", None, str)
        assert rf.pickled is False


class TestResolvedFieldAsDict:
    def _make_field(self) -> ResolvedField:
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []
        return ResolvedField("field", field_info, str)

    def test_as_dict_none(self):
        rf = self._make_field()
        assert rf.as_dict(None) is None

    def test_as_dict_with_to_dict(self):
        """A MagicMock answers both to_dict() and model_dump(). The result shows that as_dict() calls to_dict()."""
        rf = self._make_field()
        obj = MagicMock()
        obj.to_dict.return_value = {"key": "val"}
        assert rf.as_dict(obj) == {"key": "val"}

    def test_as_dict_with_model_dump(self):
        rf = self._make_field()

        class PydanticLike:
            def model_dump(self):
                return {"key": "val"}

        obj = PydanticLike()
        assert rf.as_dict(obj) == {"key": "val"}

    def test_as_dict_with_datetime(self):
        rf = self._make_field()
        dt = datetime.datetime(2024, 1, 1, 12, 0)
        assert rf.as_dict(dt) == dt.isoformat()

    def test_as_dict_with_date(self):
        # A plain date must serialize to an ISO string. `datetime` subclasses
        # `date`, so the date branch sits after the datetime one.
        rf = self._make_field()
        d = datetime.date(2024, 1, 2)
        assert rf.as_dict(d) == "2024-01-02"
        assert isinstance(rf.as_dict(d), str)

    def test_as_dict_with_enum(self):
        rf = self._make_field()

        class Color(Enum):
            RED = "red"
            BLUE = "blue"

        assert rf.as_dict(Color.RED) == "red"

    def test_as_dict_with_uuid(self):
        rf = self._make_field()
        ref = uuid.UUID("12345678-1234-5678-1234-567812345678")
        assert rf.as_dict(ref) == "12345678-1234-5678-1234-567812345678"

    def test_as_dict_with_list_of_uuids(self):
        rf = self._make_field()
        refs = [uuid.uuid4(), uuid.uuid4()]
        assert rf.as_dict(refs) == [str(ref) for ref in refs]

    def test_as_dict_with_dict_of_enum_members(self):
        rf = self._make_field()

        class Size(Enum):
            SMALL = 1
            LARGE = 2

        assert rf.as_dict({"a": Size.SMALL, "b": Size.LARGE}) == {"a": 1, "b": 2}

    def test_as_dict_with_none(self):
        rf = self._make_field()
        assert rf.as_dict(None) is None

    def test_as_dict_with_list_of_values(self):
        rf = self._make_field()
        result = rf.as_dict([1, 2, 3])
        assert result == [1, 2, 3]

    def test_as_dict_with_list_of_datetimes(self):
        rf = self._make_field()
        now = datetime.datetime.now()
        result = rf.as_dict([now, now])
        assert all(isinstance(r, str) for r in result)

    def test_as_dict_with_plain_value(self):
        rf = self._make_field()
        assert rf.as_dict("hello") == "hello"
        assert rf.as_dict(42) == 42

    def test_as_dict_with_naive_time(self):
        rf = self._make_field()
        assert rf.as_dict(datetime.time(10, 30)) == "10:30:00"

    def test_as_dict_with_aware_time_keeps_microseconds_and_offset(self):
        rf = self._make_field()
        offset = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        value = datetime.time(10, 30, 0, 500, tzinfo=offset)
        assert rf.as_dict(value) == "10:30:00.000500+05:30"

    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (datetime.timedelta(hours=2), "PT2H"),
            (
                datetime.timedelta(days=1, hours=2, minutes=3, seconds=4.5),
                "P1DT2H3M4.5S",
            ),
            (datetime.timedelta(days=-1, seconds=3600), "-PT23H"),
            (datetime.timedelta(0), "PT0S"),
            (datetime.timedelta(microseconds=1), "PT0.000001S"),
            (datetime.timedelta(days=3), "P3D"),
            (datetime.timedelta(days=-3), "-P3D"),
            (datetime.timedelta(minutes=5), "PT5M"),
            (datetime.timedelta(seconds=-1.25), "-PT1.25S"),
            (datetime.timedelta(days=400), "P400D"),
        ],
    )
    def test_as_dict_with_timedelta(self, value, text):
        rf = self._make_field()
        assert rf.as_dict(value) == text

    def test_as_dict_with_bytes_writes_padded_base64(self):
        rf = self._make_field()
        assert rf.as_dict(b"\x00\xffhi") == "AP9oaQ=="
        assert rf.as_dict(b"") == ""

    def test_as_dict_with_set_orders_by_canonical_json(self):
        # The canonical texts are "10", "2.5", "9" and "null", which sort as
        # strings in that order.
        rf = self._make_field()
        assert rf.as_dict({None, 10.0, 9.0, 2.5}) == [10.0, 2.5, 9.0, None]

    def test_as_dict_with_frozenset(self):
        rf = self._make_field()
        assert rf.as_dict(frozenset({"b", "a"})) == ["a", "b"]

    def test_as_dict_with_empty_set(self):
        rf = self._make_field()
        assert rf.as_dict(set()) == []

    def test_as_dict_with_set_of_enum_members_sorts_by_value(self):
        class Size(Enum):
            # Member order and name order both differ from value order.
            SMALL = "a"
            LARGE = "c"
            MEDIUM = "b"

        rf = self._make_field()
        assert rf.as_dict({Size.SMALL, Size.LARGE, Size.MEDIUM}) == ["a", "b", "c"]

    def test_as_dict_with_set_of_uuids_sorts_by_text(self):
        rf = self._make_field()
        low = uuid.UUID("00000000-0000-0000-0000-00000000000a")
        high = uuid.UUID("f0000000-0000-0000-0000-000000000001")
        assert rf.as_dict({high, low}) == [str(low), str(high)]

    def test_as_dict_converts_items_in_every_position(self):
        rf = self._make_field()
        value = {
            "blobs": [b"\x00\xffhi"],
            "durations": {"wait": datetime.timedelta(hours=2)},
            "times": (datetime.time(9),),
        }
        assert rf.as_dict(value) == {
            "blobs": ["AP9oaQ=="],
            "durations": {"wait": "PT2H"},
            "times": ["09:00:00"],
        }


class TestResolvedFieldFail:
    def _make_field(self, name: str = "email") -> ResolvedField:
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []
        return ResolvedField(name, field_info, str)

    def test_fail_with_known_key(self):
        rf = self._make_field()
        with pytest.raises(ValidationError) as exc_info:
            rf.fail("required")
        assert "email" in exc_info.value.messages

    def test_fail_with_unknown_key(self):
        rf = self._make_field()
        with pytest.raises(ValidationError):
            rf.fail("unknown_key")

    def test_fail_unique_with_formatted_message(self):
        rf = self._make_field()
        with pytest.raises(ValidationError) as exc_info:
            rf.fail(
                "unique",
                entity_name="User",
                field_name="email",
                value="test@example.com",
            )
        assert "email" in exc_info.value.messages


class TestResolvedFieldGetAttributeName:
    def test_with_referenced_as(self):
        field_info = MagicMock()
        field_info.json_schema_extra = {"referenced_as": "alt_name"}
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("name", field_info, str)
        assert rf.get_attribute_name() == "alt_name"

    def test_without_referenced_as(self):
        field_info = MagicMock()
        field_info.json_schema_extra = None
        field_info.is_required.return_value = False
        field_info.default = None
        field_info.metadata = []

        rf = ResolvedField("name", field_info, str)
        assert rf.get_attribute_name() == "name"


class TestIsListOrSetField:
    @pytest.mark.parametrize(
        "python_type",
        [list, list[str], list[str] | None, set, set[str], frozenset[int] | None],
    )
    def test_list_and_set_types_qualify(self, python_type):
        assert is_list_or_set_field(ResolvedField("f", None, python_type)) is True

    @pytest.mark.parametrize(
        "python_type", [str, tuple[str, ...], list[str] | dict[str, int]]
    )
    def test_other_types_do_not_qualify(self, python_type):
        assert is_list_or_set_field(ResolvedField("f", None, python_type)) is False

    @pytest.mark.parametrize("field", [None, ["a"]])
    def test_a_value_that_is_not_a_resolved_field_does_not_qualify(self, field):
        assert is_list_or_set_field(field) is False


class TestHoldsOneStr:
    @pytest.mark.parametrize(
        "python_type", [str, str | None, Annotated[str, "meta"] | None]
    )
    def test_str_types_qualify(self, python_type):
        assert holds_one_str(ResolvedField("f", None, python_type)) is True

    @pytest.mark.parametrize("python_type", [int, list[str], str | int])
    def test_other_types_do_not_qualify(self, python_type):
        assert holds_one_str(ResolvedField("f", None, python_type)) is False

    def test_a_value_that_is_not_a_resolved_field_does_not_qualify(self):
        assert holds_one_str("name") is False


class TestConvertPydanticErrors:
    def test_field_required_normalization(self):
        """'Field required' is normalized to 'is required'."""
        from pydantic import BaseModel
        from pydantic import ValidationError as PydanticValidationError

        class M(BaseModel):
            name: str

        with pytest.raises(PydanticValidationError) as exc_info:
            M()  # type: ignore[call-arg]

        errors = convert_pydantic_errors(exc_info.value)
        assert errors["name"] == ["is required"]

    def test_value_error_prefix_stripped(self):
        """'Value error, ...' prefix is stripped."""
        from pydantic import BaseModel, model_validator
        from pydantic import ValidationError as PydanticValidationError

        class M(BaseModel):
            x: int = 0

            @model_validator(mode="after")
            def check(self):
                raise ValueError("bad value")

        with pytest.raises(PydanticValidationError) as exc_info:
            M()

        errors = convert_pydantic_errors(exc_info.value)
        assert any("bad value" in msg for msgs in errors.values() for msg in msgs)

    def test_a_tuple_item_error_names_no_item(self):
        from pydantic import BaseModel
        from pydantic import ValidationError as PydanticValidationError

        class M(BaseModel):
            pair: tuple[int, int]

        with pytest.raises(PydanticValidationError) as exc_info:
            M(pair=(1, "x"))

        errors = convert_pydantic_errors(exc_info.value, M)
        assert errors == {
            "pair": [
                "Input should be a valid integer, unable to parse string as an integer"
            ]
        }

    def test_an_aliased_list_item_error_names_no_item(self):
        from pydantic import BaseModel, Field
        from pydantic import ValidationError as PydanticValidationError

        class M(BaseModel):
            scores: list[int] = Field(alias="points")

        with pytest.raises(PydanticValidationError) as exc_info:
            M(points=[1, "x"])

        errors = convert_pydantic_errors(exc_info.value, M)
        assert errors == {
            "points": [
                "Input should be a valid integer, unable to parse string as an integer"
            ]
        }

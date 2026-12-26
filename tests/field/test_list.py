from typing import Annotated, Literal, Optional, Union

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Dict, Float, Integer, List, String
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.spec import FieldSpec


class StringListVO(ValueObject):
    items: List(content_type=String)


class IntegerListVO(ValueObject):
    items: List(content_type=Integer)


class FloatListVO(ValueObject):
    items: List(content_type=Float)


class DictListVO(ValueObject):
    items: List(content_type=Dict)


class InnerVO(ValueObject):
    foo: String()


class OuterVO(ValueObject):
    items: List(content_type=ValueObjectField(InnerVO))


class NotAVO(Entity):
    foo: String()


class Foo(Aggregate):
    foos: List(content_type=ValueObjectField("InnerVO"))


class TestListFieldContentType:
    def test_list_field_with_string_content_type(self):
        vo = StringListVO(items=["hello", "world"])
        assert vo.items == ["hello", "world"]

    def test_list_field_with_integer_content_type(self):
        vo = IntegerListVO(items=[1, 2, 3])
        assert vo.items == [1, 2, 3]

        with pytest.raises(ValidationError):
            IntegerListVO(items=[1, "hello"])

    def test_list_field_with_float_content_type(self):
        vo = FloatListVO(items=[1.2, 3.4, 5.6])
        assert vo.items == [1.2, 3.4, 5.6]

        with pytest.raises(ValidationError):
            FloatListVO(items=[1.2, "hello"])

    def test_list_field_with_non_list_value(self):
        with pytest.raises(ValidationError):
            StringListVO(items="hello")

    def test_list_field_with_value_object_content_type(self):
        vo = OuterVO(items=[InnerVO(foo="bar"), InnerVO(foo="baz")])
        assert len(vo.items) == 2

    def test_list_field_with_invalid_value_object(self):
        with pytest.raises(Exception):
            List(content_type=ValueObjectField(NotAVO))

    def test_list_field_with_value_object_string_is_resolved(self, test_domain):
        test_domain.register(InnerVO)
        test_domain.register(Foo)
        test_domain.init(traverse=False)

        # domain.init() resolves the "InnerVO" string reference to the class.
        field_meta = Foo.__protean_field_meta__["foos"]
        assert field_meta.content_type.value_object_cls == InnerVO


class TestListFieldThroughAggregates:
    def test_list_with_string_content_in_to_dict(self):
        vo = StringListVO(items=["hello", "world"])
        assert vo.to_dict()["items"] == ["hello", "world"]

    def test_list_with_integer_content_in_to_dict(self):
        vo = IntegerListVO(items=[1, 2, 3])
        assert vo.to_dict()["items"] == [1, 2, 3]

    def test_list_with_float_content_in_to_dict(self):
        vo = FloatListVO(items=[1.2, 3.4, 5.6])
        assert vo.to_dict()["items"] == [1.2, 3.4, 5.6]

    def test_an_omitted_list_defaults_to_an_empty_list(self):
        assert StringListVO().items == []

    def test_list_with_dict_content_in_to_dict(self):
        vo = DictListVO(items=[{"a": 1}, {"b": 2}])
        assert vo.to_dict()["items"] == [{"a": 1}, {"b": 2}]

    def test_list_with_value_object_content_in_to_dict(self):
        vo = OuterVO(items=[InnerVO(foo="bar"), InnerVO(foo="baz")])
        result = vo.to_dict()
        assert result["items"] == [{"foo": "bar"}, {"foo": "baz"}]


class TestListFieldFactory:
    def test_list_with_raw_type_content(self):
        spec = List(content_type=int)
        assert isinstance(spec, FieldSpec)
        assert spec.python_type == list[int]

    def test_list_with_fieldspec_non_union_type(self):
        # A required Integer resolves to `int`, so the list type has no Optional.
        spec = List(content_type=Integer(required=True))
        assert isinstance(spec, FieldSpec)
        assert spec.python_type == list[int]

    @pytest.mark.parametrize(
        "content_type",
        [
            Literal[2, 10],
            Literal[2] | Literal[10],  # noqa: PYI030
            Union[int, str],  # noqa: UP007
            Optional[int],  # noqa: UP045
            int | None,
            Annotated[int, "crew size"],
            list[int],
            dict[str, int],
        ],
        ids=str,
    )
    def test_a_typing_form_is_the_item_type(self, content_type):
        spec = List(content_type=content_type)

        assert spec.python_type == list[content_type]
        assert spec.content_type == content_type

    def test_items_are_checked_against_a_literal_content_type(self):
        class Crew(ValueObject):
            sizes: List(content_type=Literal[2, 10])

        assert Crew(sizes=[2, 10]).sizes == [2, 10]
        with pytest.raises(ValidationError):
            Crew(sizes=[3])

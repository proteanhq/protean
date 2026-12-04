"""An untyped ``Dict()`` field accepts only JSON content.

A value the field cannot store as JSON (a ``datetime``, a ``Decimal``, a set,
a nested tuple, any other object, or a non-``str`` key) raises ``ValidationError``
keyed on the field name, on construction and on assignment.
"""

from datetime import datetime
from decimal import Decimal

import pytest
from pydantic_core import PydanticCustomError

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError
from protean.fields import Dict, List, String, ValueObject
from protean.fields.spec import _require_json_content


class Thing:
    pass


class Product(BaseAggregate):
    name = String()
    attributes = Dict()


class Dimension(BaseValueObject):
    unit = String()


class Shelf(BaseAggregate):
    dimensions = Dict(value_type=ValueObject(Dimension))
    readings = List()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Product)
    test_domain.register(Dimension)
    test_domain.register(Shelf)
    test_domain.init(traverse=False)


NON_JSON_VALUES = [
    pytest.param(datetime(2026, 1, 1), "datetime", id="datetime"),
    pytest.param(Decimal("9.99"), "Decimal", id="decimal"),
    pytest.param({"red", "blue"}, "set", id="set"),
    pytest.param(("red", "blue"), "tuple", id="tuple"),
    pytest.param(Thing(), "Thing", id="object"),
]


def _wrappings(value):
    return {
        "in_dict": {"listed_at": value},
        "in_list": {"history": [value]},
        "in_list_in_dict": {"items": [{"meta": {"at": value}}]},
        "in_top_level_list": [{"at": value}],
    }


def _error_messages(exc_info):
    messages = exc_info.value.messages
    assert list(messages) == ["attributes"]
    return messages["attributes"]


@pytest.mark.parametrize("value, type_name", NON_JSON_VALUES)
@pytest.mark.parametrize(
    "wrapping",
    ["in_dict", "in_list", "in_list_in_dict", "in_top_level_list"],
)
class TestNonJsonValueIsRejected:
    def test_on_construction(self, value, type_name, wrapping):
        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes=_wrappings(value)[wrapping])

        messages = _error_messages(exc_info)
        assert len(messages) == 1
        assert f"of type {type_name}" in messages[0]

    def test_on_assignment(self, value, type_name, wrapping):
        product = Product(name="Lamp")

        with pytest.raises(ValidationError) as exc_info:
            product.attributes = _wrappings(value)[wrapping]

        messages = _error_messages(exc_info)
        assert len(messages) == 1
        assert f"of type {type_name}" in messages[0]
        assert product.attributes == {}


class TestNonStrKeyIsRejected:
    @pytest.mark.parametrize(
        "value",
        [{1: "first"}, {"nested": {1: "first"}}, {"rows": [{(1, 2): "x"}]}],
        ids=["top_level", "nested", "in_list"],
    )
    def test_on_construction(self, value):
        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes=value)

        messages = _error_messages(exc_info)
        assert len(messages) == 1
        assert "a JSON key must be a str" in messages[0]

    def test_on_assignment(self):
        product = Product(name="Lamp")

        with pytest.raises(ValidationError) as exc_info:
            product.attributes = {1: "first"}

        assert "a JSON key must be a str" in _error_messages(exc_info)[0]


class TestErrorMessage:
    def test_names_the_type_and_the_path(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({"items": [{"listed_at": datetime(2026, 1, 1)}]})

        assert str(exc_info.value) == (
            "Value at 'items[0].listed_at' is of type datetime, which JSON cannot store"
        )

    def test_names_a_bad_key_and_its_path(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({"meta": {1: "first"}})

        assert str(exc_info.value) == (
            "Key 1 at 'meta' is of type int, but a JSON key must be a str"
        )

    def test_names_a_list_index(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content([Decimal(1)])

        assert str(exc_info.value) == (
            "Value at '[0]' is of type Decimal, which JSON cannot store"
        )


JSON_CONTENT = {
    "name": "Lamp",
    "price": 9.5,
    "stock": 3,
    "active": True,
    "discontinued": False,
    "note": None,
    "tags": ["red", "blue"],
    "sizes": [{"label": "S", "widths": [1, 2.5]}, {"label": "M", "widths": []}],
    "nested": {"deeper": {"deepest": [None, True, 0, ""]}},
    "empty": {},
}


class TestJsonContentIsAccepted:
    def test_nested_json_content_persists_and_loads_back_equal(self, test_domain):
        product = Product(name="Lamp", attributes=JSON_CONTENT)
        test_domain.repository_for(Product).add(product)

        loaded = test_domain.repository_for(Product).get(product.id)

        assert loaded.attributes == JSON_CONTENT

    def test_top_level_list(self):
        product = Product(name="Lamp", attributes=[1, "two", {"three": [3.0]}])

        assert product.attributes == [1, "two", {"three": [3.0]}]

    def test_top_level_tuple_is_stored_as_a_list(self):
        product = Product(name="Lamp", attributes=("red", "blue"))

        assert product.attributes == ["red", "blue"]

    def test_empty_dict_and_default(self):
        assert Product(name="Lamp", attributes={}).attributes == {}
        assert Product(name="Lamp").attributes == {}

    def test_assignment(self):
        product = Product(name="Lamp")

        product.attributes = JSON_CONTENT

        assert product.attributes == JSON_CONTENT


class TestFieldsOutsideTheRule:
    def test_typed_dict_still_builds_value_objects(self):
        shelf = Shelf(
            dimensions={"width": Dimension(unit="cm"), "height": {"unit": "mm"}}
        )

        assert shelf.dimensions == {
            "width": Dimension(unit="cm"),
            "height": Dimension(unit="mm"),
        }

    def test_untyped_list_still_accepts_a_datetime(self):
        moment = datetime(2026, 1, 1)

        shelf = Shelf(readings=[moment])

        assert shelf.readings == [moment]

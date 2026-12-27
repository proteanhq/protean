"""``from_dict`` and a repository load build the value objects in a collection of collections."""

import pytest

from protean import Aggregate, ValueObject
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import List, String, auto, field
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city: String(required=True)
    ref: str | None = field(default=None, init=False)


class Route(Aggregate):
    route_id: str = auto(identifier=True)
    rows: List(content_type=List(content_type=ValueObjectField(Address)))
    cubes: List(content_type=List(content_type=List(content_type=Address)))
    named: List(content_type=dict[str, Address])
    unique: List(content_type=set[Address])
    gaps: List(content_type=list[Address] | None)


OSLO = {"city": "Oslo"}

CASES = [
    pytest.param("rows", [[OSLO], []], [[Address(**OSLO)], []], id="list"),
    pytest.param("cubes", [[[OSLO]]], [[[Address(**OSLO)]]], id="list-of-lists"),
    pytest.param("named", [{"a": OSLO}], [{"a": Address(**OSLO)}], id="dict"),
    pytest.param("unique", [[OSLO]], [{Address(**OSLO)}], id="set"),
    pytest.param("gaps", [[OSLO], None], [[Address(**OSLO)], None], id="optional"),
]


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Address)
    test_domain.register(Route)
    test_domain.init(traverse=False)


@pytest.mark.parametrize(("name", "dicts", "objects"), CASES)
class TestEachShape:
    def test_from_dict_builds_the_objects(self, name, dicts, objects):
        route = Route.from_dict({name: dicts})

        assert getattr(route, name) == objects

    def test_a_rebuild_builds_the_objects(self, name, dicts, objects):
        route = Route(**{name: objects})

        rebuilt = Route.from_dict(route.to_dict(), rebuild=True)

        assert getattr(rebuilt, name) == objects

    def test_an_entity_takes_the_objects_of_its_value_object(
        self, name, dicts, objects
    ):
        payload = value_object_from_entity(Route)(route_id="r1", **{name: objects})

        assert getattr(Route.from_value_object(payload), name) == objects

    def test_the_constructor_refuses_the_dicts(self, name, dicts, objects):
        with pytest.raises(ValidationError) as exc:
            Route(**{name: dicts})

        [message] = exc.value.messages[name]
        assert "Address.from_dict" in message


def test_a_repository_loads_the_objects(test_domain):
    address = Address.from_dict({"city": "Oslo", "ref": "r1"}, rebuild=True)
    route = Route(rows=[[address]])
    test_domain.repository_for(Route).add(route)

    loaded = test_domain.repository_for(Route).get(route.route_id)

    assert loaded.rows == [[address]]
    assert loaded.rows[0][0].ref == "r1"


def test_a_nested_item_that_does_not_build_reports_its_error():
    with pytest.raises(ValidationError) as exc:
        Route.from_dict({"rows": [[OSLO], [{}]]})

    assert exc.value.messages == {"city": ["is required"]}

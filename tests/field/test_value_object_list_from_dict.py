"""``from_dict`` on a class with a ``ValueObjectList`` field."""

import copy

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import HasMany, Integer, String, ValueObjectList, field
from protean.fields import ValueObject as ValueObjectField

UNDERSCORE_KEY_MESSAGE = "is an internal key, and from_dict does not take it"
INIT_FALSE_KEY_MESSAGE = "is an `init=False` field, and from_dict does not take it"


class Addr(ValueObject):
    city: String(required=True)
    ref: str | None = field(default=None, init=False)


class Depot(Aggregate):
    name: String(required=True)
    addrs = ValueObjectList(content_type=ValueObjectField(Addr))
    tags = ValueObjectList(content_type=str)


class Bay(Entity):
    name: String(required=True)
    addrs = ValueObjectList(content_type=ValueObjectField(Addr))


class NamedDepot(Aggregate):
    name: String(required=True)
    addrs = ValueObjectList(content_type=ValueObjectField("Addr"))


class Item(Entity):
    qty: Integer()


class Order(Aggregate, fact_events=True):
    name: String(required=True)
    items = HasMany(Item)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Addr)
    test_domain.register(Depot)
    test_domain.register(Bay, part_of=Depot)
    test_domain.register(NamedDepot)
    test_domain.register(Order)
    test_domain.register(Item, part_of=Order)
    test_domain.init(traverse=False)


def messages_from(cls, data):
    with pytest.raises(ValidationError) as exc:
        cls.from_dict(data)
    return exc.value.messages


class TestDeclaredList:
    def test_builds_each_item(self):
        depot = Depot.from_dict({"name": "a", "addrs": [{"city": "P"}]})

        assert depot.addrs == [Addr(city="P")]
        assert isinstance(depot.addrs[0], Addr)

    def test_refuses_an_init_false_key_in_an_item(self):
        data = {"name": "a", "addrs": [{"city": "P", "ref": "R"}]}

        assert messages_from(Depot, data) == {"ref": [INIT_FALSE_KEY_MESSAGE]}

    def test_reports_an_item_error_with_the_outer_errors(self):
        data = {"addrs": [{"city": "P", "ref": "R"}]}

        assert messages_from(Depot, data) == {
            "ref": [INIT_FALSE_KEY_MESSAGE],
            "name": ["is required"],
        }

    def test_refuses_an_underscore_key_in_an_item(self):
        data = {"name": "a", "addrs": [{"city": "P", "_x": 1}]}

        assert messages_from(Depot, data) == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    def test_keys_a_failed_field_check_under_the_field_of_the_item(self):
        assert messages_from(Depot, {"name": "a", "addrs": [{}]}) == {
            "city": ["is required"]
        }

    def test_reports_the_errors_of_every_item(self):
        data = {"name": "a", "addrs": [{"city": "P", "ref": "R"}, {}]}

        assert messages_from(Depot, data) == {
            "ref": [INIT_FALSE_KEY_MESSAGE],
            "city": ["is required"],
        }

    def test_reports_an_item_error_with_the_outer_errors_on_an_entity(self):
        data = {"addrs": [{"city": "P", "ref": "R"}]}

        assert messages_from(Bay, data) == {
            "ref": [INIT_FALSE_KEY_MESSAGE],
            "name": ["is required"],
        }

    def test_a_failed_dict_item_leaves_a_non_dict_item_unreported(self):
        assert messages_from(Depot, {"name": "a", "addrs": [{}, 3]}) == {
            "city": ["is required"]
        }

    def test_leaves_the_callers_dict_unchanged_after_a_failed_build(self):
        data = {"name": "a", "addrs": [{"city": "P", "ref": "R"}, {"city": "Q"}]}
        before = copy.deepcopy(data)

        messages_from(Depot, data)

        assert data == before

    def test_keeps_an_item_that_is_already_built(self):
        built = Addr(city="P")

        depot = Depot.from_dict({"name": "a", "addrs": [built, {"city": "Q"}]})

        assert depot.addrs == [built, Addr(city="Q")]
        assert depot.addrs[0] is built

    @pytest.mark.parametrize(
        "addrs, message",
        [
            ({"city": "P"}, "\"{'city': 'P'}\" value must be of list type."),
            ([3], "Invalid value [3]"),
        ],
    )
    def test_a_value_that_holds_no_item_dict_gets_the_constructor_error(
        self, addrs, message
    ):
        with pytest.raises(ValidationError) as exc:
            Depot(name="a", addrs=addrs)

        assert exc.value.messages == {"addrs": [message]}
        assert messages_from(Depot, {"name": "a", "addrs": addrs}) == {
            "addrs": [message]
        }

    def test_builds_a_list_of_primitive_values(self):
        depot = Depot.from_dict({"name": "a", "tags": ["x", {"a": 1}]})

        assert depot.tags == ["x", "{'a': 1}"]


class TestValueObjectGivenByName:
    def test_builds_each_item(self):
        depot = NamedDepot.from_dict({"name": "a", "addrs": [{"city": "P"}]})

        assert depot.addrs == [Addr(city="P")]

    def test_refuses_an_init_false_key_in_an_item(self):
        data = {"name": "a", "addrs": [{"city": "P", "ref": "R"}]}

        assert messages_from(NamedDepot, data) == {"ref": [INIT_FALSE_KEY_MESSAGE]}


class TestGeneratedList:
    def test_fact_event_builds_each_item(self):
        event = Order._fact_event_cls.from_dict({"name": "a", "items": [{"qty": 1}]})

        assert [item.qty for item in event.items] == [1]
        assert isinstance(event.items[0], ValueObject)

    def test_fact_event_refuses_an_underscore_key_in_an_item(self):
        data = {"name": "a", "items": [{"qty": 1, "_x": 1}]}

        assert messages_from(Order._fact_event_cls, data) == {
            "_x": [UNDERSCORE_KEY_MESSAGE]
        }

    def test_entity_derived_value_object_refuses_an_underscore_key_in_an_item(self):
        data = {"name": "a", "items": [{"qty": 1, "_x": 1}]}

        assert messages_from(value_object_from_entity(Order), data) == {
            "_x": [UNDERSCORE_KEY_MESSAGE]
        }

"""``from_dict`` reports association type errors with a refused key or a failed nested build."""

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.entity import invariant
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Integer, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.from_dict import UNDERSCORE_KEY_MESSAGE

REFUSED = [UNDERSCORE_KEY_MESSAGE]
ITEMS_ERROR = "Value assigned to 'items' is not of type 'Item'"
NOTE_ERROR = "Value assigned to 'note' is not of type 'Note'"
CRATES_ERROR = "Value assigned to 'crates' is not of type 'Crate'"


class Addr(ValueObject):
    city: String(required=True)


class Item(Entity):
    qty: Integer()


class Note(Entity):
    text: String(required=True)


class Order(Aggregate):
    name: String(required=True)
    addr = ValueObjectField(Addr)
    items = HasMany(Item)
    note = HasOne(Note)


class Crate(Entity):
    qty: Integer()


class Guarded(Aggregate):
    name: String(required=True)
    crates = HasMany(Crate)

    @invariant.post
    def has_crates(self):
        if not self.crates:
            raise ValidationError({"_entity": ["needs crates"]})


class Part(Entity):
    code: String()


class Assembly(Entity):
    name: String(required=True)
    parts = HasMany(Part)


class Machine(Aggregate):
    name: String(required=True)
    assemblies = HasMany(Assembly)


class Parcel(Entity):
    weight: Integer()


def fail_on_every_value(value):
    raise RuntimeError("carrier lookup failed")


class Shipment(Aggregate):
    carrier: String(required=True, validators=[fail_on_every_value])
    parcels = HasMany(Parcel)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Addr, part_of=Order)
    test_domain.register(Item, part_of=Order)
    test_domain.register(Note, part_of=Order)
    test_domain.register(Guarded)
    test_domain.register(Crate, part_of=Guarded)
    test_domain.register(Machine)
    test_domain.register(Assembly, part_of=Machine)
    test_domain.register(Part, part_of=Assembly)
    test_domain.register(Shipment)
    test_domain.register(Parcel, part_of=Shipment)
    test_domain.init(traverse=False)


def errors_of(build, *args, **kwargs):
    with pytest.raises(ValidationError) as exc:
        build(*args, **kwargs)
    return exc.value.messages


class TestAssociationTypeErrors:
    @pytest.mark.parametrize(
        "values, association_errors",
        [
            ({"items": 42}, [ITEMS_ERROR]),
            ({"items": None}, [ITEMS_ERROR]),
            ({"items": [{"qty": 1}, 42]}, [ITEMS_ERROR]),
            ({"note": 42}, [NOTE_ERROR]),
            ({"items": 42, "note": 42}, [ITEMS_ERROR, NOTE_ERROR]),
        ],
    )
    def test_join_the_error_of_a_refused_key(self, values, association_errors):
        data = {"name": "a", "_version": 3, **values}

        assert errors_of(Order.from_dict, data) == {
            "_version": REFUSED,
            "_entity": association_errors,
        }

    @pytest.mark.parametrize("value", [42, None])
    def test_match_the_constructor_error_for_the_value_alone(self, value):
        assert errors_of(Order, name="a", items=value) == {"_entity": [ITEMS_ERROR]}

    def test_a_tuple_of_children_is_the_wrong_type_as_in_the_constructor(self):
        values = {"name": "a", "items": (Item(qty=1),)}

        assert errors_of(Order, **values) == {"_entity": [ITEMS_ERROR]}
        assert errors_of(Order.from_dict, {**values, "_version": 3}) == {
            "_version": REFUSED,
            "_entity": [ITEMS_ERROR],
        }

    def test_join_the_error_of_a_failed_nested_build(self):
        data = {"name": "a", "addr": {}, "items": 42}

        assert errors_of(Order.from_dict, data) == {
            "addr.city": ["is required"],
            "_entity": [ITEMS_ERROR],
        }

    def test_join_the_error_of_a_failed_field_check(self):
        data = {"name": 1, "_version": 3, "items": 42}

        assert errors_of(Order.from_dict, data) == {
            "_version": REFUSED,
            "name": ["Input should be a valid string"],
            "_entity": [ITEMS_ERROR],
        }

    @pytest.mark.parametrize("value", [42, "x", [{"qty": 1}, 42]])
    def test_are_reported_without_running_an_invariant(self, value):
        data = {"name": "a", "_version": 3, "crates": value}

        assert errors_of(Guarded.from_dict, data) == {
            "_version": REFUSED,
            "_entity": [CRATES_ERROR],
        }

    def test_are_reported_for_an_entity(self):
        data = {"name": "a", "_owner": None, "parts": 42}

        assert errors_of(Assembly.from_dict, data) == {
            "_owner": REFUSED,
            "_entity": ["Value assigned to 'parts' is not of type 'Part'"],
        }

    def test_are_reported_in_rebuild_mode(self):
        data = {"id": "1", "name": "a", "_x": 1, "items": 42}

        assert errors_of(Order.from_dict, data, rebuild=True) == {
            "_x": REFUSED,
            "_entity": [ITEMS_ERROR],
        }

    def test_are_reported_when_a_validator_raises_another_exception(self):
        data = {"carrier": "a", "_version": 3, "parcels": 42}

        assert errors_of(Shipment.from_dict, data) == {
            "_version": REFUSED,
            "_entity": ["Value assigned to 'parcels' is not of type 'Parcel'"],
        }


class TestValuesWithNoAssociationError:
    @pytest.mark.parametrize(
        "values",
        [
            {"note": None},
            {"note": {"text": "fragile"}},
            {"items": []},
            {"items": {"qty": 1}},
            {"items": [{"qty": 1}, {"qty": 2}]},
        ],
    )
    def test_only_the_refused_key_is_reported(self, values):
        data = {"name": "a", "_version": 3, **values}

        assert errors_of(Order.from_dict, data) == {"_version": REFUSED}

    def test_a_field_with_a_failed_nested_build_reports_that_build_alone(self):
        data = {"name": "a", "items": [{"qty": "z"}, 42]}

        assert list(errors_of(Order.from_dict, data)) == ["qty"]

    def test_the_constructor_still_reports_the_field_check_alone(self):
        assert errors_of(Order, name=1, items=42) == {
            "name": ["Input should be a valid string"]
        }

    def test_a_value_object_made_from_the_aggregate_reports_each_value_once(self):
        order_value = value_object_from_entity(Order)
        data = {"name": "a", "_x": 1, "addr": 42, "items": 42}

        errors = errors_of(order_value.from_dict, data)

        assert set(errors) == {"_x", "addr", "items"}
        assert len(errors["addr"]) == 1
        assert errors["items"] == ["Input should be a valid list"]

    def test_a_target_that_is_still_a_name_is_not_checked(self):
        class Basket(Aggregate):
            name: String(required=True)
            fruits = HasMany("Fruit")
            label = HasOne("Label")

        data = {"name": "a", "_version": 3, "fruits": 42, "label": 42}

        assert errors_of(Basket.from_dict, data) == {"_version": REFUSED}


class TestHeldChild:
    @pytest.mark.parametrize("others", [[], [42]])
    def test_keeps_its_owner_when_from_dict_raises(self, others):
        owner = Guarded.from_dict({"name": "o", "crates": [{"qty": 1}]})
        crate = owner.crates[0]

        with pytest.raises(ValidationError):
            Guarded.from_dict({"name": "a", "_version": 3, "crates": [crate, *others]})

        assert crate._owner is owner
        assert owner.crates == [crate]

    def test_of_a_has_one_field_keeps_its_owner_when_from_dict_raises(self):
        owner = Order.from_dict({"name": "o", "note": {"text": "fragile"}})
        note = owner.note

        with pytest.raises(ValidationError):
            Order.from_dict({"name": "a", "_version": 3, "note": note})

        assert note._owner is owner
        assert owner.note is note

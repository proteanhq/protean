import pytest

from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError

from .elements import Building, BuildingStatus


@pytest.fixture(autouse=True)
def register_vo(test_domain):
    test_domain.register(Building)


def test_base_value_object_has_no_defaults_hook():
    assert hasattr(BaseValueObject, "defaults") is False


def test_that_building_is_marked_as_done_if_4_floors():
    building = Building.build(name="Foo", floors=4)

    assert building.status == BuildingStatus.DONE.value


def test_that_building_is_marked_as_wip_if_below_4_floors():
    building = Building.build(name="Foo", floors=1)

    assert building.status == BuildingStatus.WIP.value


def test_that_build_keeps_a_given_status():
    building = Building.build(name="Foo", floors=1, status=BuildingStatus.DONE.value)

    assert building.status == BuildingStatus.DONE.value


def test_that_build_runs_the_post_invariant_on_a_given_status():
    with pytest.raises(ValidationError) as exc:
        Building.build(name="Foo", floors=4, status=BuildingStatus.WIP.value)

    assert exc.value.messages == {"status": ["should be DONE"]}


def test_that_building_cannot_be_WIP_if_above_4_floors(test_domain):
    with pytest.raises(ValidationError):
        Building(name="Foo", floors=4, status=BuildingStatus.WIP.value)

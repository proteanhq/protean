import pytest

from protean import Aggregate, Entity
from protean.exceptions import ValidationError

from .elements import Area, Building, BuildingStatus


@pytest.mark.parametrize("base", [Entity, Aggregate])
def test_base_has_no_defaults_hook(base):
    assert hasattr(base, "defaults") is False


class TestFactory:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Area)
        test_domain.register(Building)
        test_domain.init(traverse=False)

    def test_that_building_is_marked_as_done_if_4_floors(self):
        building = Building.build(name="Foo", floors=4)

        assert building.status == BuildingStatus.DONE.value

    def test_that_building_is_marked_as_wip_if_below_4_floors(self):
        building = Building.build(name="Foo", floors=1)

        assert building.status == BuildingStatus.WIP.value

    def test_that_build_keeps_a_given_status(self):
        building = Building.build(
            name="Foo", floors=1, status=BuildingStatus.DONE.value
        )

        assert building.status == BuildingStatus.DONE.value

    def test_that_build_runs_the_post_invariant_on_a_given_status(self):
        building = Building.build(name="Foo", floors=4, status=BuildingStatus.WIP.value)

        with pytest.raises(ValidationError) as exc:
            Area(name="Downtown", buildings=[building])

        assert exc.value.messages == {
            "_entity": ["Building status should be DONE if floors are above 4"]
        }


class TestInvariantValidation:
    def test_that_building_cannot_be_WIP_if_above_4_floors(self, test_domain):
        test_domain.register(Area)
        test_domain.register(Building)
        test_domain.init(traverse=False)

        building = Building(name="Foo", floors=4, status=BuildingStatus.WIP.value)

        with pytest.raises(ValidationError) as exc:
            Area(name="Downtown", buildings=[building])

        assert exc.value.messages == {
            "_entity": ["Building status should be DONE if floors are above 4"]
        }

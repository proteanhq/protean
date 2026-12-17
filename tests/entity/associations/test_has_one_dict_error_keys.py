import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.entity import invariant
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import HasOne, String
from protean.fields import ValueObject as ValueObjectField


class Email(ValueObject):
    address: String(required=True)


class Badge(Entity, part_of="User"):
    code: String(required=True)

    @invariant.post(code="BADGE_LOWERCASE")
    def code_is_uppercase(self):
        if self.code and not self.code.isupper():
            raise ValidationError({"code": ["is lowercase"]})


class Medal(Entity, part_of="Profile"):
    code: String(required=True)

    @invariant.post(code="BADGE_LOWERCASE")
    def code_is_uppercase(self):
        if self.code and not self.code.isupper():
            raise ValidationError({"code": ["is lowercase"]})


class Profile(Entity, part_of="User"):
    code: String()
    email = ValueObjectField(Email)
    badge = HasOne(Medal)


class User(Aggregate, fact_events=True):
    code: String()
    email = ValueObjectField(Email)
    badge = HasOne(Badge)
    profile = HasOne(Profile)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Email)
    test_domain.register(User)
    test_domain.register(Profile)
    test_domain.register(Badge)
    test_domain.register(Medal)
    test_domain.init(traverse=False)


def _assign(value):
    User().badge = value


def _assign_on_entity(value):
    Profile().badge = value


@pytest.mark.parametrize(
    "build, target",
    [
        pytest.param(lambda value: User(badge=value), "Badge", id="construction"),
        pytest.param(_assign, "Badge", id="assignment"),
        pytest.param(
            lambda value: Profile(badge=value), "Medal", id="entity-construction"
        ),
        pytest.param(_assign_on_entity, "Medal", id="entity-assignment"),
    ],
)
class TestHasOneDictErrorKeys:
    def test_missing_field_is_keyed_under_the_association(self, build, target):
        with pytest.raises(ValidationError) as exc:
            build({})

        assert exc.value.messages == {"badge.code": ["is required"]}
        assert "code" not in exc.value.messages

    def test_invariant_error_keeps_its_code_and_location(self, build, target):
        with pytest.raises(ValidationError) as exc:
            build({"code": "gold"})

        assert exc.value.messages == {"badge.code": ["is lowercase"]}
        assert "BADGE_LOWERCASE" in exc.value.codes
        assert exc.value.location == target


def test_valid_dict_builds_and_links_the_child_entity():
    user = User(badge={"code": "GOLD"})

    assert user.badge.code == "GOLD"
    assert user.badge.user_id == user.id


def test_fact_event_keys_value_object_and_has_one_errors():
    with pytest.raises(ValidationError) as exc:
        User._fact_event_cls(email={}, badge={"x": "y"})

    assert exc.value.messages == {
        "email.address": ["is required"],
        "badge.code": ["is required"],
        "badge.x": ["Extra inputs are not permitted"],
    }


def test_projected_value_object_keys_nested_errors():
    projected = value_object_from_entity(Profile)

    with pytest.raises(ValidationError) as exc:
        projected(email={"x": "y"}, badge={"x": "y"})

    assert exc.value.messages == {
        "email.address": ["is required"],
        "email.x": ["Extra inputs are not permitted"],
        "badge.code": ["is required"],
        "badge.x": ["Extra inputs are not permitted"],
    }


def test_projected_value_object_prefixes_two_levels():
    projected = value_object_from_entity(User)

    with pytest.raises(ValidationError) as exc:
        projected(profile={"email": {"x": "y"}})

    assert exc.value.messages == {
        "profile.email.address": ["is required"],
        "profile.email.x": ["Extra inputs are not permitted"],
    }

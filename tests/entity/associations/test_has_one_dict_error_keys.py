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


def _build_on_entity(value):
    return Profile(badge=value)


def _assign_on_entity(value):
    profile = Profile()
    profile.badge = value
    return profile


ON_AGGREGATE = [
    pytest.param(lambda value: User(badge=value), id="construction"),
    pytest.param(_assign, id="assignment"),
]
ON_ENTITY = [
    pytest.param(_build_on_entity, id="entity-construction"),
    pytest.param(_assign_on_entity, id="entity-assignment"),
]


@pytest.mark.parametrize("build", [*ON_AGGREGATE, *ON_ENTITY])
def test_missing_field_is_keyed_under_the_association(build):
    with pytest.raises(ValidationError) as exc:
        build({})

    assert exc.value.messages == {"badge.code": ["is required"]}


@pytest.mark.parametrize("build", ON_AGGREGATE)
def test_invariant_error_is_keyed_by_the_childs_field(build):
    with pytest.raises(ValidationError) as exc:
        build({"code": "gold"})

    assert exc.value.messages == {"code": ["is lowercase"]}
    assert exc.value.codes == ["BADGE_LOWERCASE"]
    assert exc.value.location == "User"


@pytest.mark.parametrize("build", ON_ENTITY)
def test_invariant_on_an_unattached_parent_waits_for_the_aggregate(build):
    profile = build({"code": "gold"})
    assert profile.badge.code == "gold"

    user = User()
    with pytest.raises(ValidationError) as exc:
        user.profile = profile

    assert exc.value.messages == {"code": ["is lowercase"]}
    assert exc.value.codes == ["BADGE_LOWERCASE"]
    assert exc.value.location == "User"
    assert user.profile is None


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

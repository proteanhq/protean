"""A dict passed where a ``HasOne`` entity is expected reports each error under
a dotted key that starts with the association's name."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity, invariant
from protean.core.value_object import BaseValueObject, value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import HasOne, String, ValueObject


class Email(BaseValueObject):
    address: String(required=True)


class Badge(BaseEntity):
    code: String(required=True)

    @invariant.post(code="BADGE_LOWERCASE")
    def code_is_uppercase(self):
        if self.code and not self.code.isupper():
            raise ValidationError({"code": ["is lowercase"]})


class Medal(BaseEntity):
    code: String(required=True)

    @invariant.post(code="BADGE_LOWERCASE")
    def code_is_uppercase(self):
        if self.code and not self.code.isupper():
            raise ValidationError({"code": ["is lowercase"]})


class Profile(BaseEntity):
    code: String()
    email = ValueObject(Email)
    badge = HasOne(Medal)


class User(BaseAggregate):
    code: String()
    email = ValueObject(Email)
    badge = HasOne(Badge)
    profile = HasOne(Profile)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Email)
    test_domain.register(User, fact_events=True)
    test_domain.register(Profile, part_of=User)
    test_domain.register(Badge, part_of=User)
    test_domain.register(Medal, part_of=Profile)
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

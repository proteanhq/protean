"""A dict passed where a value object is expected reports each error under a
dotted key that starts with the outer field's name."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity, invariant
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError
from protean.fields import HasOne, Identifier, String, ValueObject


class Email(BaseValueObject):
    address: String(required=True)

    @invariant.post(code="EMAIL_MALFORMED")
    def has_at_sign(self):
        if self.address and "@" not in self.address:
            raise ValidationError({"address": ["is malformed"]})


class Street(BaseValueObject):
    line: String(required=True)


class Address(BaseValueObject):
    city: String(required=True)
    street = ValueObject(Street)


class Profile(BaseEntity):
    address: String()
    email = ValueObject(Email)


class User(BaseAggregate):
    address: String()
    email = ValueObject(Email)
    home = ValueObject(Address)
    profile = HasOne(Profile)


class Register(BaseCommand):
    address: String()
    email = ValueObject(Email)


class Registered(BaseEvent):
    address: String()
    email = ValueObject(Email)


class UserCard(BaseProjection):
    user_id = Identifier(identifier=True)


class FindUser(BaseQuery):
    address: String()
    email = ValueObject(Email)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Email)
    test_domain.register(Street)
    test_domain.register(Address)
    test_domain.register(User)
    test_domain.register(Profile, part_of=User)
    test_domain.register(Register, part_of=User)
    test_domain.register(Registered, part_of=User)
    test_domain.register(UserCard)
    test_domain.register(FindUser, part_of=UserCard)
    test_domain.init(traverse=False)


def _assign_on_aggregate(value):
    User().email = value


def _assign_on_entity(value):
    Profile().email = value


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda value: User(email=value), id="aggregate"),
        pytest.param(lambda value: Profile(email=value), id="entity"),
        pytest.param(lambda value: Register(email=value), id="command"),
        pytest.param(lambda value: Registered(email=value), id="event"),
        pytest.param(lambda value: FindUser(email=value), id="query"),
        pytest.param(_assign_on_aggregate, id="aggregate-assignment"),
        pytest.param(_assign_on_entity, id="entity-assignment"),
    ],
)
class TestDictErrorKeys:
    def test_missing_field_is_keyed_under_the_outer_field(self, build):
        with pytest.raises(ValidationError) as exc:
            build({})

        assert exc.value.messages == {"email.address": ["is required"]}
        assert "address" not in exc.value.messages

    def test_misspelled_field_is_keyed_under_the_outer_field(self, build):
        with pytest.raises(ValidationError) as exc:
            build({"adress": "a@b.c"})

        assert exc.value.messages == {
            "email.address": ["is required"],
            "email.adress": ["Extra inputs are not permitted"],
        }

    def test_invariant_error_keeps_its_code(self, build):
        with pytest.raises(ValidationError) as exc:
            build({"address": "no-at-sign"})

        assert exc.value.messages == {"email.address": ["is malformed"]}
        assert "EMAIL_MALFORMED" in exc.value.codes

    def test_valid_dict_raises_no_error(self, build):
        build({"address": "a@b.c"})


def test_valid_dict_builds_the_value_object():
    assert User(email={"address": "a@b.c"}).email == Email(address="a@b.c")
    assert Register(email={"address": "a@b.c"}).email == Email(address="a@b.c")


def test_value_object_instance_still_sets():
    user = User()
    user.email = Email(address="a@b.c")

    assert user.email == Email(address="a@b.c")


def test_value_nested_two_levels_has_both_prefixes():
    with pytest.raises(ValidationError) as exc:
        User(home={"city": "Pune", "street": {}})

    assert exc.value.messages == {"home.street.line": ["is required"]}


def test_value_object_built_by_the_caller_keeps_its_own_key():
    with pytest.raises(ValidationError) as exc:
        Email()

    assert exc.value.messages == {"address": ["is required"]}


def test_wrong_type_on_a_command_keeps_the_field_key():
    with pytest.raises(ValidationError) as exc:
        Register(email="a@b.c")

    assert list(exc.value.messages) == ["email"]

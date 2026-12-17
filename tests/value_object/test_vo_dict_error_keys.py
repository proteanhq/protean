import pytest

from protean import Aggregate, Command, Entity, Event, Projection, Query, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import HasOne, Identifier, String
from protean.fields import ValueObject as ValueObjectField


class Email(ValueObject):
    address: String(required=True)

    @invariant.post(code="EMAIL_MALFORMED")
    def has_at_sign(self):
        if self.address and "@" not in self.address:
            raise ValidationError({"address": ["is malformed"]})


class Street(ValueObject):
    line: String(required=True)


class Address(ValueObject):
    city: String(required=True)
    street = ValueObjectField(Street)


class Profile(Entity, part_of="User"):
    address: String()
    email = ValueObjectField(Email)


class User(Aggregate):
    address: String()
    email = ValueObjectField(Email)
    home = ValueObjectField(Address)
    profile = HasOne(Profile)


class Register(Command, part_of=User):
    address: String()
    email = ValueObjectField(Email)


class Registered(Event, part_of=User):
    address: String()
    email = ValueObjectField(Email)


class UserCard(Projection):
    user_id = Identifier(identifier=True)


class FindUser(Query, part_of=UserCard):
    address: String()
    email = ValueObjectField(Email)


class Contact(ValueObject):
    address: String()
    email = ValueObjectField(Email, required=True)


class ChangeEmail(Command, part_of=User):
    address: String()
    email = ValueObjectField(Email, required=True)
    home = ValueObjectField(Address)


class EmailChanged(Event, part_of=User):
    address: String()
    email = ValueObjectField(Email, required=True)
    home = ValueObjectField(Address)


class FindByEmail(Query, part_of=UserCard):
    address: String()
    email = ValueObjectField(Email, required=True)


class NamedContact(ValueObject):
    email = ValueObjectField("Email", required=True)


class NamedChangeEmail(Command, part_of=User):
    email = ValueObjectField("Email", required=True)


class NamedEmailChanged(Event, part_of=User):
    email = ValueObjectField("Email", required=True)


class NamedFindByEmail(Query, part_of=UserCard):
    email = ValueObjectField("Email", required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Email)
    test_domain.register(Street)
    test_domain.register(Address)
    test_domain.register(User)
    test_domain.register(Profile)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(UserCard)
    test_domain.register(FindUser)
    test_domain.register(Contact)
    test_domain.register(ChangeEmail)
    test_domain.register(EmailChanged)
    test_domain.register(FindByEmail)
    test_domain.register(NamedContact)
    test_domain.register(NamedChangeEmail)
    test_domain.register(NamedEmailChanged)
    test_domain.register(NamedFindByEmail)
    test_domain.init(traverse=False)


def _assign_on_aggregate(value):
    user = User()
    user.email = value
    return user


def _assign_on_entity(value):
    profile = Profile()
    profile.email = value
    return profile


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

    def test_invariant_error_keeps_its_location(self, build):
        with pytest.raises(ValidationError) as exc:
            build({"address": "no-at-sign"})

        assert exc.value.location == "Email"

    def test_valid_dict_builds_the_value_object(self, build):
        assert build({"address": "a@b.c"}).email == Email(address="a@b.c")


def test_value_object_instance_still_sets():
    user = User()
    user.email = Email(address="a@b.c")

    assert user.email == Email(address="a@b.c")


@pytest.mark.parametrize(
    "element_cls",
    [Contact, ChangeEmail, EmailChanged, FindByEmail],
    ids=["value-object", "command", "event", "query"],
)
def test_required_field_is_keyed_under_the_outer_field(element_cls):
    with pytest.raises(ValidationError) as exc:
        element_cls(email={"adress": "a@b.c"})

    assert exc.value.messages == {
        "email.address": ["is required"],
        "email.adress": ["Extra inputs are not permitted"],
    }


NAMED_TARGET_ELEMENTS = pytest.mark.parametrize(
    "element_cls",
    [NamedContact, NamedChangeEmail, NamedEmailChanged, NamedFindByEmail],
    ids=["value-object", "command", "event", "query"],
)


@NAMED_TARGET_ELEMENTS
def test_required_field_with_a_string_target_builds_from_a_dict(element_cls):
    assert element_cls(email={"address": "a@b.c"}).email == Email(address="a@b.c")


@NAMED_TARGET_ELEMENTS
def test_required_field_with_a_string_target_is_keyed_under_the_outer_field(
    element_cls,
):
    with pytest.raises(ValidationError) as exc:
        element_cls(email={})

    assert exc.value.messages == {"email.address": ["is required"]}


@pytest.mark.parametrize(
    "element_cls",
    [User, ChangeEmail, EmailChanged],
    ids=["aggregate", "command", "event"],
)
def test_value_nested_two_levels_has_both_prefixes(element_cls):
    with pytest.raises(ValidationError) as exc:
        element_cls(
            email={"address": "a@b.c"}, home={"city": "Pune", "street": {"x": "y"}}
        )

    assert exc.value.messages == {
        "home.street.line": ["is required"],
        "home.street.x": ["Extra inputs are not permitted"],
    }


def test_value_object_inside_a_value_object_built_by_the_caller():
    with pytest.raises(ValidationError) as exc:
        Address(city="Pune", street={"x": "y"})

    assert exc.value.messages == {
        "street.line": ["is required"],
        "street.x": ["Extra inputs are not permitted"],
    }


def test_unbound_descriptor_keeps_the_inner_keys():
    with pytest.raises(ValidationError) as exc:
        ValueObjectField(Email)._load({"adress": "a@b.c"})

    assert exc.value.messages == {
        "address": ["is required"],
        "adress": ["Extra inputs are not permitted"],
    }


def test_value_object_built_by_the_caller_keeps_its_own_key():
    with pytest.raises(ValidationError) as exc:
        Email()

    assert exc.value.messages == {"address": ["is required"]}


def test_wrong_type_on_a_command_keeps_the_field_key():
    with pytest.raises(ValidationError) as exc:
        Register(email="a@b.c")

    assert list(exc.value.messages) == ["email"]

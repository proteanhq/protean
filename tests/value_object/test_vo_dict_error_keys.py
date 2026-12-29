import pytest

from protean import Aggregate, Command, Entity, Event, Projection, Query, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import auto


class Email(ValueObject):
    address: str

    @invariant.post(code="EMAIL_MALFORMED")
    def has_at_sign(self):
        if self.address and "@" not in self.address:
            raise ValidationError({"address": ["is malformed"]})


class Street(ValueObject):
    line: str


class Address(ValueObject):
    city: str
    street = ValueObjectField(Street)


class Profile(Entity, part_of="User"):
    address: str | None = None
    email = ValueObjectField(Email)


class User(Aggregate):
    address: str | None = None
    email = ValueObjectField(Email)
    home = ValueObjectField(Address)
    profile: Profile | None = None


class Register(Command, part_of=User):
    address: str | None = None
    email = ValueObjectField(Email)


class Registered(Event, part_of=User):
    address: str | None = None
    email = ValueObjectField(Email)


class UserCard(Projection):
    user_id: str = auto(identifier=True)


class FindUser(Query, part_of=UserCard):
    address: str | None = None
    email = ValueObjectField(Email)


class Contact(ValueObject):
    address: str | None = None
    email = ValueObjectField(Email, required=True)


class ChangeEmail(Command, part_of=User):
    address: str | None = None
    email = ValueObjectField(Email, required=True)
    home = ValueObjectField(Address)


class EmailChanged(Event, part_of=User):
    address: str | None = None
    email = ValueObjectField(Email, required=True)
    home = ValueObjectField(Address)


class FindByEmail(Query, part_of=UserCard):
    address: str | None = None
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


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda value: User.from_dict({"email": value}), id="aggregate"),
        pytest.param(lambda value: Profile.from_dict({"email": value}), id="entity"),
        pytest.param(lambda value: Register.from_dict({"email": value}), id="command"),
        pytest.param(lambda value: Registered.from_dict({"email": value}), id="event"),
        pytest.param(lambda value: FindUser.from_dict({"email": value}), id="query"),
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
        element_cls.from_dict({"email": {"adress": "a@b.c"}})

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
    built = element_cls.from_dict({"email": {"address": "a@b.c"}})

    assert built.email == Email(address="a@b.c")


@NAMED_TARGET_ELEMENTS
def test_required_field_with_a_string_target_is_keyed_under_the_outer_field(
    element_cls,
):
    with pytest.raises(ValidationError) as exc:
        element_cls.from_dict({"email": {}})

    assert exc.value.messages == {"email.address": ["is required"]}


@pytest.mark.parametrize(
    "element_cls",
    [User, ChangeEmail, EmailChanged],
    ids=["aggregate", "command", "event"],
)
def test_value_nested_two_levels_has_both_prefixes(element_cls):
    with pytest.raises(ValidationError) as exc:
        element_cls.from_dict(
            {
                "email": {"address": "a@b.c"},
                "home": {"city": "Pune", "street": {"x": "y"}},
            }
        )

    assert exc.value.messages == {
        "home.street.line": ["is required"],
        "home.street.x": ["Extra inputs are not permitted"],
    }


def test_value_object_inside_a_value_object_built_with_from_dict():
    with pytest.raises(ValidationError) as exc:
        Address.from_dict({"city": "Pune", "street": {"x": "y"}})

    assert exc.value.messages == {
        "street.line": ["is required"],
        "street.x": ["Extra inputs are not permitted"],
    }


def test_unbound_descriptor_refuses_a_dict_under_the_entity_key():
    with pytest.raises(ValidationError) as exc:
        ValueObjectField(Email)._load({"address": "a@b.c"})

    assert exc.value.messages == {
        "_entity": [
            "Expected an Email object and got a dict. Build it with Email.from_dict(...)."
        ]
    }


def test_value_object_built_by_the_caller_keeps_its_own_key():
    with pytest.raises(ValidationError) as exc:
        Email()

    assert exc.value.messages == {"address": ["is required"]}


def test_wrong_type_on_a_command_keeps_the_field_key():
    with pytest.raises(ValidationError) as exc:
        Register(email="a@b.c")

    assert list(exc.value.messages) == ["email"]

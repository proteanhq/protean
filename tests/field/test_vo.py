import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, Reference, String
from protean.fields import ValueObject as ValueObjectField
from protean.fields.embedded import _ShadowField
from protean.utils.reflection import fields


class Address(ValueObject):
    street: String()
    city: String()


class User(Aggregate):
    email: String()
    address = ValueObjectField(Address)


class _RaisesValueError:
    def __init__(self, message="rejected"):
        self.message = message

    def __call__(self, value):
        raise ValueError(self.message)


class _RaisesValidationError:
    def __call__(self, value):
        raise ValidationError("rejected")


class Email(ValueObject):
    address: String()


class AccountWithThreeValidators(Aggregate):
    email = ValueObjectField(
        Email,
        validators=[
            _RaisesValueError("a"),
            _RaisesValidationError(),
            _RaisesValueError("b"),
        ],
    )


class AccountWithRequiredBackup(Aggregate):
    email = ValueObjectField(Email, validators=[_RaisesValueError()])
    backup = ValueObjectField(Email, required=True)


class AccountView(Projection):
    account_id = Identifier(identifier=True)
    email = ValueObjectField(Email, validators=[_RaisesValueError()])
    backup = ValueObjectField(Email, required=True)


class Owner(Aggregate):
    name: String()


class Post(Entity, part_of=Owner):
    owner = Reference(Owner, validators=[_RaisesValueError()])


class MoneyWithRequiredAmount(ValueObject):
    amount = String(required=True)


class MoneyWithOptionalAmount(ValueObject):
    amount = String(required=False)


def test_value_object_associated_class(test_domain):
    test_domain.register(Address)
    test_domain.register(User)

    assert fields(User)["address"].value_object_cls == Address


def test_value_object_to_cls_is_always_a_base_value_object_subclass(test_domain):
    class Address(Entity):
        street_address: String()

    with pytest.raises(IncorrectUsageError) as exc:

        class User(Aggregate):
            email: String()
            address = ValueObjectField(Address)

    assert exc.value.args[0] == (
        "`Address` is not a valid Value Object and cannot be embedded in a Value Object field"
    )


class TestShadowField:
    def test_shadow_field_as_dict_raises_not_implemented_error(self):
        shadow_field = _ShadowField(
            owner=None, field_name="test_field", field_obj=String()
        )

        with pytest.raises(NotImplementedError):
            shadow_field.as_dict("test_value")

    def test_shadow_field_delete_resets_values(self, test_domain):
        test_domain.register(Address)

        test_domain.register(User)

        user = User(email="test@example.com")
        user.address = Address(street="123 Main St")

        shadow_field = fields(User)["address"].embedded_fields["street"]
        shadow_field.__delete__(user)

        # The test passes when no exception is raised.
        assert True

    def test_shadow_field_reset_values_pops_field_name(self, test_domain):
        test_domain.register(Address)

        test_domain.register(User)

        user = User(email="test@example.com")
        user.address = Address(street="123 Main St")

        shadow_field = fields(User)["address"].embedded_fields["street"]
        shadow_field._reset_values(user)

        # The test passes when no exception is raised.
        assert True

    def test_shadow_field_set_method_does_nothing(self, test_domain):
        test_domain.register(Address)

        test_domain.register(User)

        user = User(email="test@example.com")
        user.address = Address(street="123 Main St")

        shadow_field = fields(User)["address"].embedded_fields["street"]
        shadow_field.__set__(user, "test_value")

        # The test passes when no exception is raised.
        assert True

    def test_shadow_field_cast_to_type_returns_value_as_is(self):
        shadow_field = _ShadowField(
            owner=None, field_name="test_field", field_obj=String()
        )

        assert shadow_field._cast_to_type("test") == "test"
        assert shadow_field._cast_to_type(123) == 123
        assert shadow_field._cast_to_type(None) is None
        assert shadow_field._cast_to_type({"key": "value"}) == {"key": "value"}
        assert shadow_field._cast_to_type([1, 2, 3]) == [1, 2, 3]
        assert shadow_field._cast_to_type(True) is True


class TestValueObjectField:
    def test_value_object_field_delete_resets_values(self, test_domain):
        test_domain.register(Address)

        test_domain.register(User)

        user = User(email="test@example.com")
        user.address = Address(street="123 Main St", city="Boston")

        assert user.address is not None
        assert user.address.street == "123 Main St"

        vo_field = fields(User)["address"]
        vo_field.__delete__(user)

        assert user.address is None

    def test_value_object_field_resolve_to_cls_constructs_embedded_fields(
        self, test_domain
    ):
        test_domain.register(Address)

        vo_field = ValueObjectField("Address")

        vo_field._resolve_to_cls(test_domain, Address, None)

        assert "street" in vo_field.embedded_fields
        assert "city" in vo_field.embedded_fields
        assert isinstance(vo_field.embedded_fields["street"], _ShadowField)
        assert isinstance(vo_field.embedded_fields["city"], _ShadowField)

    def test_value_object_field_with_string_reference_behavior(self, test_domain):
        test_domain.register(Address)

        vo_field = ValueObjectField("Address")

        assert vo_field.value_object_cls == "Address"
        assert isinstance(vo_field.value_object_cls, str)


class TestValueObjectFieldEdgeCases:
    def test_value_object_field_with_none_value(self, test_domain):
        test_domain.register(Address)

        test_domain.register(User)

        user = User(email="test@example.com")

        user.address = None

        assert user.address is None

    def test_value_object_field_as_dict_with_none_value(self, test_domain):
        test_domain.register(Address)

        vo_field = ValueObjectField(Address)

        result = vo_field.as_dict(None)
        assert result is None

    def test_value_object_field_cast_to_type_with_invalid_value(self, test_domain):
        from protean.exceptions import ValidationError

        test_domain.register(Address)

        vo_field = ValueObjectField(Address)

        # Only a dict or an Address instance is valid.
        with pytest.raises(ValidationError) as exc_info:
            vo_field._cast_to_type("invalid_value")

        assert "unlinked" in exc_info.value.messages

        with pytest.raises(ValidationError):
            vo_field._cast_to_type(123)

        with pytest.raises(ValidationError):
            vo_field._cast_to_type([1, 2, 3])


class TestValueObjectFieldValidatorErrors:
    """A validator error on a ``ValueObject`` field is reported under the field name."""

    @pytest.fixture
    def email_cls(self, test_domain):
        test_domain.register(Email)

        return Email

    def _register_aggregate(self, test_domain, email_cls, validator):
        class Account(Aggregate):
            email = ValueObjectField(email_cls, validators=[validator])

        test_domain.register(Account)

        test_domain.init(traverse=False)
        return Account

    def test_value_error_on_construction_is_reported_under_field_name(
        self, test_domain, email_cls
    ):
        account_cls = self._register_aggregate(
            test_domain, email_cls, _RaisesValueError()
        )

        with pytest.raises(ValidationError) as exc:
            account_cls(email=email_cls(address="a"))

        assert exc.value.messages == {"email": ["rejected"]}
        assert type(exc.value.messages) is dict
        assert "_entity" not in exc.value.messages

    def test_value_error_on_assignment_is_reported_under_field_name(
        self, test_domain, email_cls
    ):
        account_cls = self._register_aggregate(
            test_domain, email_cls, _RaisesValueError()
        )
        account = account_cls()

        with pytest.raises(ValidationError) as exc:
            account.email = email_cls(address="a")

        assert exc.value.messages == {"email": ["rejected"]}
        assert type(exc.value.messages) is dict

    def test_value_error_on_update_data_is_reported_under_field_name(
        self, test_domain, email_cls
    ):
        account_cls = self._register_aggregate(
            test_domain, email_cls, _RaisesValueError()
        )
        account = account_cls()

        with pytest.raises(ValidationError) as exc:
            account._update_data({"email": email_cls(address="a")})

        assert exc.value.messages == {"email": ["rejected"]}

    def test_validation_error_on_construction_is_reported_under_field_name(
        self, test_domain, email_cls
    ):
        account_cls = self._register_aggregate(
            test_domain, email_cls, _RaisesValidationError()
        )

        with pytest.raises(ValidationError) as exc:
            account_cls(email=email_cls(address="a"))

        assert exc.value.messages == {"email": ["rejected"]}

    def test_every_validator_message_is_reported_in_order(self, test_domain, email_cls):
        test_domain.register(AccountWithThreeValidators)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            AccountWithThreeValidators(email=email_cls(address="a"))

        assert exc.value.messages == {"email": ["a", "rejected", "b"]}

    def test_missing_required_sibling_is_reported_with_the_validator_error(
        self, test_domain, email_cls
    ):
        test_domain.register(AccountWithRequiredBackup)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            AccountWithRequiredBackup(email=email_cls(address="a"))

        assert exc.value.messages == {
            "email": ["rejected"],
            "backup": ["is required"],
        }

    def test_missing_required_sibling_is_reported_on_a_projection(
        self, test_domain, email_cls
    ):
        test_domain.register(AccountView)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            AccountView(account_id="1", email=email_cls(address="a"))

        assert exc.value.messages == {
            "email": ["rejected"],
            "backup": ["is required"],
        }


class TestReferenceFieldValidatorErrors:
    """A validator's ``ValueError`` on a ``Reference`` field is reported under the field name."""

    @pytest.fixture
    def post_cls(self, test_domain):
        test_domain.register(Owner)
        test_domain.register(Post)

        test_domain.init(traverse=False)
        return Owner, Post

    def test_value_error_on_construction_is_reported_under_field_name(self, post_cls):
        owner_cls, post_cls = post_cls

        with pytest.raises(ValidationError) as exc:
            post_cls(owner=owner_cls(name="a"))

        assert exc.value.messages == {"owner": ["rejected"]}

    def test_value_error_on_assignment_is_reported_under_field_name(self, post_cls):
        owner_cls, post_cls = post_cls
        post = post_cls()

        with pytest.raises(ValidationError) as exc:
            post.owner = owner_cls(name="a")

        assert exc.value.messages == {"owner": ["rejected"]}


@pytest.mark.parametrize(
    "owner_required, inner_required, stored_required",
    [
        (True, True, True),
        (True, False, False),
        (False, True, False),
        (False, False, False),
    ],
)
def test_shadow_field_stored_required_needs_owner_and_inner_required(
    owner_required, inner_required, stored_required
):
    money_cls = MoneyWithRequiredAmount if inner_required else MoneyWithOptionalAmount
    owner = ValueObjectField(money_cls, required=owner_required)
    shadow_field = _ShadowField(
        owner=owner,
        field_name="money_amount",
        field_obj=String(required=inner_required),
        required=inner_required,
    )

    assert shadow_field.stored_required is stored_required
    assert shadow_field.required is inner_required

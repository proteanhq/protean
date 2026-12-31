import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field
from protean.fields.association import _Reference
from protean.fields.embedded import (
    _ShadowField,
    embedded_value_object_cls,
    stored_columns,
)
from protean.utils.reflection import fields


class Address(ValueObject):
    street: str | None = None
    city: str | None = None


class User(Aggregate):
    email: str | None = None
    address: Address | None = None


class _RaisesValueError:
    def __init__(self, message="rejected"):
        self.message = message

    def __call__(self, value):
        raise ValueError(self.message)


class _RaisesValidationError:
    def __call__(self, value):
        raise ValidationError("rejected")


class Email(ValueObject):
    address: str | None = None


class AccountWithThreeValidators(Aggregate):
    email: Email | None = field(
        default=None,
        validators=[
            _RaisesValueError("a"),
            _RaisesValidationError(),
            _RaisesValueError("b"),
        ],
    )


class AccountWithRequiredBackup(Aggregate):
    email: Email | None = field(default=None, validators=[_RaisesValueError()])
    backup: Email


class AccountView(Projection):
    account_id: str = field(identifier=True, max_length=255)
    email: Email | None = field(default=None, validators=[_RaisesValueError()])
    backup: Email


class Owner(Aggregate):
    name: str | None = None


class Post(Entity, part_of=Owner):
    owner = _Reference(Owner, validators=[_RaisesValueError()])


class MoneyWithRequiredAmount(ValueObject):
    amount: str


class MoneyWithOptionalAmount(ValueObject):
    amount: str | None = None


def test_value_object_associated_class(test_domain):
    test_domain.register(Address)
    test_domain.register(User)

    assert embedded_value_object_cls(fields(User)["address"]) is Address


class TestShadowField:
    def test_shadow_field_as_dict_raises_not_implemented_error(self):
        shadow_field = _ShadowField(
            owner=None, field_name="test_field", field_obj=FieldSpec(str)
        )

        with pytest.raises(NotImplementedError):
            shadow_field.as_dict("test_value")

    def test_shadow_field_cast_to_type_returns_value_as_is(self):
        shadow_field = _ShadowField(
            owner=None, field_name="test_field", field_obj=FieldSpec(str)
        )

        assert shadow_field._cast_to_type("test") == "test"
        assert shadow_field._cast_to_type(123) == 123
        assert shadow_field._cast_to_type(None) is None
        assert shadow_field._cast_to_type({"key": "value"}) == {"key": "value"}
        assert shadow_field._cast_to_type([1, 2, 3]) == [1, 2, 3]
        assert shadow_field._cast_to_type(True) is True


class TestEmbeddedValueObjectValidatorErrors:
    """A validator error on a value object field is reported under the field name."""

    @pytest.fixture
    def email_cls(self, test_domain):
        test_domain.register(Email)

        return Email

    def _register_aggregate(self, test_domain, email_cls, validator):
        class Account(Aggregate):
            email: email_cls | None = field(default=None, validators=[validator])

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

    def test_the_first_validator_that_raises_is_reported(self, test_domain, email_cls):
        test_domain.register(AccountWithThreeValidators)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            AccountWithThreeValidators(email=email_cls(address="a"))

        assert exc.value.messages == {"email": ["a"]}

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
    """A validator's ``ValueError`` on a ``_Reference`` field is reported under the field name."""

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


@pytest.mark.parametrize("element_cls", [Aggregate, Entity, Projection])
@pytest.mark.parametrize(
    "annotation, stored_required",
    [
        (MoneyWithRequiredAmount, True),
        (MoneyWithRequiredAmount | None, False),
        (MoneyWithOptionalAmount, False),
        (MoneyWithOptionalAmount | None, False),
    ],
)
def test_columns_of_a_required_annotated_field_follow_whether_it_accepts_none(
    element_cls, annotation, stored_required
):
    namespace = {"__annotations__": {"price": annotation}, "price": field()}
    if element_cls is Projection:
        namespace["__annotations__"]["id"] = str
        namespace["id"] = field(identifier=True)
    holder = type("Holder", (element_cls,), namespace)
    price = fields(holder)["price"]

    assert price.required
    assert [column.stored_required for column in stored_columns(price).values()] == [
        stored_required
    ]

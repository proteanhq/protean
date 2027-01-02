import pytest

from protean.exceptions import IncorrectUsageError, NotSupportedError, ValidationError
from protean.utils.globals import current_domain
from protean.utils.reflection import attributes, declared_fields

from .elements import (
    Account,
    Balance,
    Currency,
    Email,
    MyOrgEmail,
    PolymorphicConnection,
    PolymorphicOwner,
    User,
)


class AbstractBalance(Balance, abstract=True):
    amount: float | None = None


def test_vo_marked_abstract_cannot_be_instantiated():
    with pytest.raises(NotSupportedError) as exc:
        AbstractBalance(amount=100.0)

    assert (
        str(exc.value)
        == "AbstractBalance class has been marked abstract and cannot be instantiated"
    )


def test_positional_list_raises():
    with pytest.raises(TypeError) as exc:
        Balance([Currency.CAD.value, 0.0])

    assert str(exc.value) == (
        "Balance takes keyword arguments only. "
        "Build it from a dict of values as Balance(**(template | {...}))."
    )


def test_positional_dict_raises():
    with pytest.raises(TypeError) as exc:
        Balance({"currency": Currency.CAD.value, "amount": 0.0})

    assert str(exc.value) == (
        "Balance takes keyword arguments only. "
        "Build it from a dict of values as Balance(**(template | {...}))."
    )


class TestEquivalence:
    def test_two_value_objects_with_equal_values_are_considered_equal(self):
        email1 = Email.from_address("john.doe@gmail.com")
        email2 = Email.from_address("john.doe@gmail.com")

        assert email1 == email2

    def test_that_two_value_objects_with_different_values_are_different(self):
        email3 = Email.from_address("john.doe@gmail.com")
        email4 = Email.from_address("jane.doe@gmail.com")

        assert email3 != email4

    def test_that_two_value_objects_of_inherited_types_are_different_even_with_same_values(
        self,
    ):
        email = Email.from_address("john.doe@gmail.com")
        my_org_email = MyOrgEmail.from_address("john.doe@gmail.com")

        assert email != my_org_email

    def test_generated_value_object_hash(self):
        email = Email.from_address("john.doe@gmail.com")
        other = Email.from_address("jane.doe@gmail.com")

        assert hash(email) == hash(Email.from_address("john.doe@gmail.com"))
        assert hash(email) != hash(other)

    def test_that_two_value_objects_that_are_equal_have_equal_hash(self):
        email1 = Email.from_address("john.doe@gmail.com")
        email2 = Email.from_address("john.doe@gmail.com")

        assert email1 == email2
        assert hash(email1) == hash(email2)


class TestEmailVOProperties:
    def test_output_to_dict(self):
        email = Email.from_address("john.doe@gmail.com")
        assert email.to_dict() == {"address": "john.doe@gmail.com"}

    def test_repr_output_of_value_object(self):
        email = Email.from_address("john.doe@gmail.com")
        assert (
            repr(email) == "<Email: Email object ({'address': 'john.doe@gmail.com'})>"
        )

    def test_str_output_of_value_object(self):
        email = Email.from_address("john.doe@gmail.com")
        assert str(email) == "Email object ({'address': 'john.doe@gmail.com'})"

    def test_that_value_objects_are_immutable(self):
        email = Email.from_address(address="john.doe@gmail.com")
        with pytest.raises(IncorrectUsageError):
            email.address = "jane.doe@gmail.com"


class TestEmailVOStructure:
    def test_email_vo_has_address_field(self):
        assert len(declared_fields(Email)) == 1
        assert "address" in declared_fields(Email)


class TestBalanceVOStructure:
    def test_balance_vo_has_currency_and_amount_fields(self):
        assert len(declared_fields(Balance)) == 2
        assert "currency" in declared_fields(Balance)
        assert "amount" in declared_fields(Balance)

    def test_output_to_dict(self):
        balance = Balance(currency=Currency.USD.value, amount=0.0)
        assert balance.to_dict() == {"currency": "USD", "amount": 0.0}

    def test_repr_output_of_value_object(self):
        balance = Balance(currency=Currency.USD.value, amount=0.0)
        assert (
            repr(balance)
            == "<Balance: Balance object ({'currency': 'USD', 'amount': 0.0})>"
        )

    def test_str_output_of_value_object(self):
        balance = Balance(currency=Currency.USD.value, amount=0.0)
        assert str(balance) == "Balance object ({'currency': 'USD', 'amount': 0.0})"


class TestBalanceVOBehavior:
    def test_init(self):
        balance = Balance(currency=Currency.CAD.value, amount=0.0)
        assert balance is not None
        assert balance.currency == Currency.CAD
        assert balance.amount == 0.0

    def test_equivalence(self):
        balance1 = Balance(currency=Currency.USD.value, amount=0.0)
        balance2 = Balance(currency=Currency.USD.value, amount=0.0)

        assert balance1 == balance2

        balance3 = Balance(currency=Currency.INR.value, amount=0.0)

        assert balance3 != balance1

    def test_that_only_valid_currencies_can_be_assigned_to_balance_object(self):
        with pytest.raises(ValidationError):
            Balance(currency="FOO", amount=0.0)

    def test_that_only_valid_float_values_can_be_assigned_to_balance_object(self):
        with pytest.raises(ValidationError):
            Balance(currency="FOO", amount="abc")

    def test_that_a_negative_balance_less_than_one_trillion_is_invalid(self):
        with pytest.raises(ValidationError):
            Balance(currency="FOO", amount=-100000000000000.0)

    def test_that_new_balance_object_is_generated_with_replace_method(self):
        balance1 = Balance(currency=Currency.CAD.value, amount=0.0)
        balance2 = balance1.replace()

        assert balance2 is not balance1
        assert balance2 == balance1

        balance3 = balance1.replace(amount=150.0)
        assert balance1.amount == 0.0
        assert balance3.amount == 150.0

        balance4 = balance1.replace(currency="INR")
        assert balance1.currency == Currency.CAD
        assert balance4.currency == Currency.INR


class TestEmailVOBehavior:
    def test_validity(self):
        assert Email.validate("john.doe@gmail.com")
        assert not Email.validate("john.doe")
        assert not Email.validate("1234567890@gmail.com" * 26)

        with pytest.raises(ValueError):
            Email.from_address("john.doe")

    def test_init_from_constructor(self):
        email = Email(address="john.doe@gmail.com")
        assert email is not None
        assert email.address == "john.doe@gmail.com"

    def test_init_build(self):
        email = Email.from_address("john.doe@gmail.com")
        assert email is not None
        assert email.address == "john.doe@gmail.com"


class TestEmailVOEmbedding:
    @pytest.fixture(autouse=True)
    def register_user(self, test_domain):
        test_domain.register(User)

    def test_that_user_has_all_the_required_fields(self):
        assert all(
            field_name in declared_fields(User) for field_name in ["email", "name"]
        )

    def test_that_user_can_be_initialized_successfully(self):
        user = User(email=Email.from_address("john.doe@gmail.com"))
        assert user is not None
        assert user.id is not None
        assert user.email == Email.from_address(address="john.doe@gmail.com")

    def test_that_user_initialized_with_a_flattened_keyword_raises(self):
        with pytest.raises(ValidationError) as exc:
            User(email_address="john.doe@gmail.com", name="John Doe")

        assert exc.value.messages == {
            "email_address": ["Pass email=Email(...) instead"],
            "email": ["is required"],
        }

    def test_that_assigning_a_flattened_name_raises(self):
        user = User(email=Email.from_address("john.doe@gmail.com"), name="John Doe")
        current_domain.repository_for(type(user)).add(user)

        with pytest.raises(ValidationError) as exc:
            user.email_address = "jane.doe@gmail.com"

        assert exc.value.messages == {
            "email_address": ["Pass email=Email(...) instead"]
        }
        assert user.email == Email.from_address("john.doe@gmail.com")
        assert not user._state.is_changed

    def test_that_a_rejected_assignment_leaves_the_stored_value(self, test_domain):
        repo = test_domain.repository_for(User)
        user = User(email=Email.from_address("john.doe@gmail.com"), name="John Doe")
        repo.add(user)
        loaded = repo.get(user.id)

        with pytest.raises(ValidationError) as exc:
            loaded.email_address = "changed@b.c"
        repo.add(loaded)

        assert exc.value.messages == {
            "email_address": ["Pass email=Email(...) instead"]
        }
        assert repo.get(user.id).email.address == "john.doe@gmail.com"

    def test_that_reading_a_flattened_name_raises(self):
        user = User(email=Email.from_address("john.doe@gmail.com"))

        with pytest.raises(AttributeError):
            user.email_address

    def test_that_mandatory_fields_are_validated(self):
        with pytest.raises(ValidationError) as multi_exceptions:
            User()

        assert multi_exceptions.value.messages["email"] == ["is required"]

        with pytest.raises(ValidationError) as email_exception:
            User(name="John Doe")

        assert email_exception.value.messages["email"] == ["is required"]


class TestBalanceVOEmbedding:
    @pytest.fixture(autouse=True)
    def register_account(self, test_domain):
        test_domain.register(Account)

    def test_that_account_has_all_the_required_fields(self):
        assert all(
            field_name in declared_fields(Account) for field_name in ["balance", "kind"]
        )

    def test_that_account_can_be_initialized_successfully(self):
        account = Account(balance=Balance(currency="USD", amount=150.0), kind="PRIMARY")
        assert account is not None
        assert account.id is not None
        assert account.balance == Balance(currency="USD", amount=150.0)

    def test_that_account_initialized_with_flattened_keywords_raises(self):
        with pytest.raises(ValidationError) as exc:
            Account(balance_currency="USD", balance_amount=150.0, kind="PRIMARY")

        message = ["Pass balance=Balance(...) instead"]
        assert exc.value.messages == {
            "balance_currency": message,
            "balance_amount": message,
            "balance": ["is required"],
        }

    def test_that_mandatory_fields_are_validated(self):
        with pytest.raises(ValidationError) as multi_exceptions:
            Account()

        assert "balance" in multi_exceptions.value.messages
        assert multi_exceptions.value.messages["balance"] == ["is required"]
        assert "kind" in multi_exceptions.value.messages
        assert multi_exceptions.value.messages["kind"] == ["is required"]

        with pytest.raises(ValidationError) as email_exception:
            Account(kind="PRIMARY")

        assert "balance" in email_exception.value.messages
        assert email_exception.value.messages["balance"] == ["is required"]


class TestEmbeddedColumnNames:
    def test_the_value_object_declares_its_own_names(self):
        assert len(declared_fields(PolymorphicConnection)) == 2
        assert "connected_id" in declared_fields(PolymorphicConnection)
        assert "connected_type" in declared_fields(PolymorphicConnection)

    def test_the_aggregate_prefixes_each_column_with_the_field_name(self, test_domain):
        assert len(declared_fields(PolymorphicOwner)) == 2
        assert "id" in declared_fields(PolymorphicOwner)
        assert "connector" in declared_fields(PolymorphicOwner)

        test_domain.register(PolymorphicOwner)
        owner = PolymorphicOwner()
        attrs = attributes(owner)
        assert attrs is not None
        assert "connector_connected_id" in attrs
        assert "connector_connected_type" in attrs

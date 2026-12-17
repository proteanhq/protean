import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, String


class Account(Aggregate, event_sourced=True):
    email = String(unique=True, max_length=50)


class WithAnnotatedField:
    class Account(Aggregate, event_sourced=True):
        email: String(unique=True, max_length=50)


class NotEventSourced:
    class Account(Aggregate):
        email = String(unique=True, max_length=50)


class AccountWithExplicitIdentifier(Aggregate, event_sourced=True):
    code = String(identifier=True, max_length=20)
    name = String(max_length=50)


class AccountWithAutoIdentifier(Aggregate, event_sourced=True):
    name = String(max_length=50)


class AccountWithIdentifierField(Aggregate, event_sourced=True):
    account_id = Identifier(identifier=True)


class TestEventSourcedAggregateRefusesUniqueField:
    def test_decorator_raises_for_unique_field(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Account)

        message = str(exc.value)
        assert "`Account.email` declares `unique=True`" in message
        assert "`Account` is event-sourced" in message
        assert "cannot check a value across aggregates" in message

    def test_register_raises_for_unique_field(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Account)

        assert "`Account.email` declares `unique=True`" in str(exc.value)

    def test_annotated_unique_field_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(WithAnnotatedField.Account)

        assert "`Account.email` declares `unique=True`" in str(exc.value)


class TestEventSourcedAggregateAcceptsIdentifier:
    def test_explicit_identifier_is_accepted(self, test_domain):
        test_domain.register(AccountWithExplicitIdentifier)

        test_domain.init(traverse=False)

        assert AccountWithExplicitIdentifier.meta_.is_event_sourced is True

    def test_auto_identifier_is_accepted(self, test_domain):
        test_domain.register(AccountWithAutoIdentifier)

        test_domain.init(traverse=False)

        assert AccountWithAutoIdentifier.meta_.is_event_sourced is True

    def test_identifier_field_type_is_accepted(self, test_domain):
        test_domain.register(AccountWithIdentifierField)

        test_domain.init(traverse=False)

        assert AccountWithIdentifierField.meta_.is_event_sourced is True


class TestStoredAggregateKeepsUniqueCheck:
    def test_second_save_of_same_value_raises(self, test_domain):
        Account = NotEventSourced.Account
        test_domain.register(Account)

        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Account)
        repo.add(Account(email="john@example.com"))

        with pytest.raises(ValidationError) as exc:
            repo.add(Account(email="john@example.com"))

        assert exc.value.messages["email"] == [
            "Account with email 'john@example.com' is already present."
        ]

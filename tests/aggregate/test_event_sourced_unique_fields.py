import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field


class Account(Aggregate, event_sourced=True):
    email: str | None = field(unique=True, max_length=50, default=None)


class WithAnnotatedField:
    class Account(Aggregate, event_sourced=True):
        email: str | None = field(unique=True, max_length=50, default=None)


class NotEventSourced:
    class Account(Aggregate):
        email: str | None = field(unique=True, max_length=50, default=None)


class AccountWithExplicitIdentifier(Aggregate, event_sourced=True):
    code: str = field(identifier=True, max_length=20)
    name: str | None = field(max_length=50, default=None)


class AccountWithAutoIdentifier(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)


class AccountWithIdentifierField(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)


class TestEventSourcedAggregateRefusesUniqueField:
    def test_registering_raises_for_unique_field(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Account)

        message = str(exc.value)
        assert "`Account.email` declares `unique=True`" in message
        assert "`Account` is event-sourced" in message
        assert "cannot check a value across aggregates" in message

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

import warnings

import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, String


class TestEventSourcedAggregateRefusesUniqueField:
    def test_decorator_raises_for_unique_field(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.aggregate(event_sourced=True)
            class Account(BaseAggregate):
                email = String(unique=True, max_length=50)

        message = str(exc.value)
        assert "`Account.email` declares `unique=True`" in message
        assert "`Account` is event-sourced" in message
        assert "cannot check a value across aggregates" in message

    def test_register_raises_for_unique_field(self, test_domain):
        class Account(BaseAggregate):
            email = String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Account, event_sourced=True)

        assert "`Account.email` declares `unique=True`" in str(exc.value)

    def test_annotated_unique_field_raises(self, test_domain):
        class Account(BaseAggregate):
            email: String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Account, event_sourced=True)

        assert "`Account.email` declares `unique=True`" in str(exc.value)

    def test_deprecated_is_event_sourced_spelling_raises(self, test_domain):
        class Account(BaseAggregate):
            email = String(unique=True, max_length=50)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises(IncorrectUsageError) as exc:
                test_domain.register(Account, is_event_sourced=True)

        assert "`Account.email` declares `unique=True`" in str(exc.value)


class TestEventSourcedAggregateAcceptsIdentifier:
    def test_explicit_identifier_is_accepted(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            code = String(identifier=True, max_length=20)
            name = String(max_length=50)

        test_domain.init(traverse=False)

        assert Account.meta_.is_event_sourced is True

    def test_auto_identifier_is_accepted(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            name = String(max_length=50)

        test_domain.init(traverse=False)

        assert Account.meta_.is_event_sourced is True

    def test_identifier_field_type_is_accepted(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            account_id = Identifier(identifier=True)

        test_domain.init(traverse=False)

        assert Account.meta_.is_event_sourced is True


class TestStoredAggregateKeepsUniqueCheck:
    def test_second_save_of_same_value_raises(self, test_domain):
        @test_domain.aggregate
        class Account(BaseAggregate):
            email = String(unique=True, max_length=50)

        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Account)
        repo.add(Account(email="john@example.com"))

        with pytest.raises(ValidationError) as exc:
            repo.add(Account(email="john@example.com"))

        assert exc.value.messages["email"] == [
            "Account with email 'john@example.com' is already present."
        ]

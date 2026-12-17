import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import HasMany, HasOne, String


class TestEntityUnderEventSourcedAggregate:
    def test_unique_entity_field_raises_at_init(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            emails = HasMany("Email")

        test_domain.register(Account)

        class Email(Entity, part_of=Account):
            address = String(unique=True, max_length=50)

        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Email.address` declares `unique=True`" in message
        assert "`Email` belongs to the event-sourced aggregate `Account`" in message

    def test_nested_entity_raises_at_init(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            profile = HasOne("Profile")

        test_domain.register(Account)

        class Profile(Entity, part_of=Account):
            emails = HasMany("Email")

        test_domain.register(Profile)

        class Email(Entity, part_of=Profile):
            address = String(unique=True, max_length=50)

        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email` belongs to the event-sourced aggregate `Account`" in str(
            exc.value
        )

    def test_abstract_entity_raises_at_init(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            name = String(max_length=50)

        test_domain.register(Account)

        class BaseEmail(Entity, part_of=Account, abstract=True):
            address = String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`BaseEmail.address` declares `unique=True`" in str(exc.value)

    def test_entity_inheriting_unique_field_raises_at_init(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            emails = HasMany("Email")

        test_domain.register(Account)

        class AbstractEmail(Entity, abstract=True):
            address = String(unique=True, max_length=50)

        test_domain.register(AbstractEmail)

        class Email(AbstractEmail, Entity, part_of=Account):
            pass

        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email.address` declares `unique=True`" in str(exc.value)

    def test_entity_with_only_identifier_initializes(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            emails = HasMany("Email")

        test_domain.register(Account)

        class Email(Entity, part_of=Account):
            code = String(identifier=True, max_length=20)
            address = String(max_length=50)

        test_domain.register(Email)

        test_domain.init(traverse=False)

        assert Email.meta_.aggregate_cluster is Account

    def test_check_collects_the_error(self, test_domain):
        class Account(Aggregate, event_sourced=True):
            emails = HasMany("Email")

        test_domain.register(Account)

        class Email(Entity, part_of=Account):
            address = String(unique=True, max_length=50)

        test_domain.register(Email)

        report = test_domain.check(traverse=False)

        matching = [
            error
            for error in report["errors"]
            if error["element"] == "_validate_event_sourced_entity_unique_fields"
        ]
        assert len(matching) == 1
        assert "`Email.address` declares `unique=True`" in matching[0]["message"]


class TestEntityUnderStoredAggregate:
    def test_unique_entity_field_initializes(self, test_domain):
        class Account(Aggregate):
            emails = HasMany("Email")

        test_domain.register(Account)

        class Email(Entity, part_of=Account):
            address = String(unique=True, max_length=50)

        test_domain.register(Email)

        test_domain.init(traverse=False)

        assert Email.meta_.aggregate_cluster is Account

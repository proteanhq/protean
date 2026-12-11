import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import IncorrectUsageError
from protean.fields import HasMany, HasOne, String


class TestEntityUnderEventSourcedAggregate:
    def test_unique_entity_field_raises_at_init(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            emails = HasMany("Email")

        @test_domain.entity(part_of=Account)
        class Email(BaseEntity):
            address = String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Email.address` declares `unique=True`" in message
        assert "`Email` belongs to the event-sourced aggregate `Account`" in message

    def test_nested_entity_raises_at_init(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            profile = HasOne("Profile")

        @test_domain.entity(part_of=Account)
        class Profile(BaseEntity):
            emails = HasMany("Email")

        @test_domain.entity(part_of=Profile)
        class Email(BaseEntity):
            address = String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email` belongs to the event-sourced aggregate `Account`" in str(
            exc.value
        )

    def test_abstract_entity_raises_at_init(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            name = String(max_length=50)

        @test_domain.entity(part_of=Account, abstract=True)
        class BaseEmail(BaseEntity):
            address = String(unique=True, max_length=50)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`BaseEmail.address` declares `unique=True`" in str(exc.value)

    def test_entity_inheriting_unique_field_raises_at_init(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            emails = HasMany("Email")

        class AbstractEmail(BaseEntity):
            address = String(unique=True, max_length=50)

        test_domain.register(AbstractEmail, abstract=True)

        @test_domain.entity(part_of=Account)
        class Email(AbstractEmail):
            pass

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email.address` declares `unique=True`" in str(exc.value)

    def test_entity_with_only_identifier_initializes(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            emails = HasMany("Email")

        @test_domain.entity(part_of=Account)
        class Email(BaseEntity):
            code = String(identifier=True, max_length=20)
            address = String(max_length=50)

        test_domain.init(traverse=False)

        assert Email.meta_.aggregate_cluster is Account

    def test_check_collects_the_error(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            emails = HasMany("Email")

        @test_domain.entity(part_of=Account)
        class Email(BaseEntity):
            address = String(unique=True, max_length=50)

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
        @test_domain.aggregate
        class Account(BaseAggregate):
            emails = HasMany("Email")

        @test_domain.entity(part_of=Account)
        class Email(BaseEntity):
            address = String(unique=True, max_length=50)

        test_domain.init(traverse=False)

        assert Email.meta_.aggregate_cluster is Account

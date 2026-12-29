import pytest

from protean import Aggregate, Entity
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import IncorrectUsageError
from protean.fields import field


class Account(Aggregate, event_sourced=True):
    emails: list["Email"] = field(default_factory=list)


class Email(Entity, part_of=Account):
    address: str | None = field(unique=True, max_length=50, default=None)


class AccountWithIdentifiedEmails(Aggregate, event_sourced=True):
    emails: list["EmailWithOnlyIdentifier"] = field(default_factory=list)


class EmailWithOnlyIdentifier(Entity, part_of=AccountWithIdentifiedEmails):
    code: str = field(identifier=True, max_length=20)
    address: str | None = field(max_length=50, default=None)


class StoredAccount(Aggregate):
    emails: list["EmailOfStoredAccount"] = field(default_factory=list)


class EmailOfStoredAccount(Entity, part_of=StoredAccount):
    address: str | None = field(unique=True, max_length=50, default=None)


class TestEntityUnderEventSourcedAggregate:
    def test_unique_entity_field_raises_at_init(self, test_domain):
        test_domain.register(Account)
        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Email.address` declares `unique=True`" in message
        assert "`Email` belongs to the event-sourced aggregate `Account`" in message

    def test_abstract_entity_raises_at_init(self, test_domain):
        @test_domain.aggregate(event_sourced=True)
        class Account(BaseAggregate):
            name: str | None = field(max_length=50, default=None)

        @test_domain.entity(part_of=Account, abstract=True)
        class BaseEmail(BaseEntity):
            address: str | None = field(unique=True, max_length=50, default=None)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`BaseEmail.address` declares `unique=True`" in str(exc.value)

    def test_entity_with_only_identifier_initializes(self, test_domain):
        test_domain.register(AccountWithIdentifiedEmails)
        test_domain.register(EmailWithOnlyIdentifier)

        test_domain.init(traverse=False)

        assert (
            EmailWithOnlyIdentifier.meta_.aggregate_cluster
            is AccountWithIdentifiedEmails
        )

    def test_check_collects_the_error(self, test_domain):
        test_domain.register(Account)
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
        test_domain.register(StoredAccount)
        test_domain.register(EmailOfStoredAccount)

        test_domain.init(traverse=False)

        assert EmailOfStoredAccount.meta_.aggregate_cluster is StoredAccount

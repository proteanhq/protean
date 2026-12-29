import pytest

from protean import Aggregate, EventSourcedRepository
from protean.exceptions import IncorrectUsageError
from protean.utils import DomainObjects


class User(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


class CustomUserRepository(EventSourcedRepository):
    pass


class CustomAggregate(Aggregate):
    pass


class CustomRepository(EventSourcedRepository, part_of=CustomAggregate):
    pass


def test_that_event_sourced_repository_is_returned_for_event_sourced_aggregate(
    test_domain,
):
    test_domain.register(User)

    assert (
        test_domain.repository_for(User).element_type
        == DomainObjects.EVENT_SOURCED_REPOSITORY
    )


def test_that_a_custom_repository_cannot_be_associated_with_event_sourced_aggregates(
    test_domain,
):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(CustomUserRepository)

    assert (
        exc.value.args[0]
        == "Repository `CustomUserRepository` should be associated with an Aggregate"
    )


def test_that_an_event_sourced_repository_can_only_be_associated_with_an_event_sourced_aggregate(
    test_domain,
):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(CustomAggregate)
        test_domain.register(CustomRepository)

    assert exc.value.args[0] == (
        "Repository `CustomRepository` can only be associated with an Event Sourced Aggregate"
    )


class Account(Aggregate, event_sourced=True):
    name: str | None = None


class Ledger(Aggregate, event_sourced=True):
    name: str | None = None


def _another_account_aggregate() -> type[Aggregate]:
    class Account(Aggregate, event_sourced=True):
        name: str | None = None

    return Account


class AccountESRepository(EventSourcedRepository, part_of=Account):
    def find_es_custom(self):
        return []


class AccountESRepositoryWithStringPartOf(AccountESRepository, part_of="Account"):
    pass


class AccountAuditRepository(EventSourcedRepository, part_of=Account):
    pass


class TestRegisteredEventSourcedRepositoryIsReturned:
    def test_a_registered_event_sourced_repository_is_returned(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountESRepository)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Account)

        assert isinstance(repo, AccountESRepository)
        assert hasattr(repo, "find_es_custom")

    def test_a_repository_registered_with_a_string_part_of_is_returned(
        self, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(AccountESRepositoryWithStringPartOf)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Account)

        assert isinstance(repo, AccountESRepositoryWithStringPartOf)
        assert hasattr(repo, "find_es_custom")

    def test_a_repository_is_generated_when_none_is_registered(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Account)

        assert repo.element_type == DomainObjects.EVENT_SOURCED_REPOSITORY
        assert not isinstance(repo, AccountESRepository)
        assert type(repo).__name__ == "AccountRepository"

    def test_a_repository_registered_for_another_aggregate_is_not_returned(
        self, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(Ledger)
        test_domain.register(AccountESRepository)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Ledger)

        assert not isinstance(repo, AccountESRepository)
        assert repo.meta_.part_of is Ledger

    def test_the_last_registered_repository_is_returned(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountESRepository)
        test_domain.register(AccountAuditRepository)
        test_domain.init(traverse=False)

        assert isinstance(test_domain.repository_for(Account), AccountAuditRepository)

    def test_a_class_registered_again_keeps_its_place(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountESRepository)
        test_domain.register(AccountAuditRepository)
        test_domain.register(AccountESRepository)
        test_domain.init(traverse=False)

        assert isinstance(test_domain.repository_for(Account), AccountAuditRepository)

    def test_an_aggregate_with_the_same_name_does_not_share_the_repository(
        self, test_domain
    ):
        other_account = _another_account_aggregate()
        assert other_account.__name__ == Account.__name__

        test_domain.register(Account)
        test_domain.register(other_account)
        test_domain.register(AccountESRepository)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(other_account)

        assert not isinstance(repo, AccountESRepository)
        assert repo.meta_.part_of is other_account

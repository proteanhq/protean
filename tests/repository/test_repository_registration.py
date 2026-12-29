import pytest

from protean import Aggregate, Entity, Repository
from protean.core.repository import repository_factory
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import field
from protean.utils import _fully_qualified_name
from tests.shared import ELASTICSEARCH_URI

from . import string_part_of_repository
from .elements import Person, PersonRepository


class AnnotatedRepository(Repository, part_of=Person):
    def special_method(self):
        pass


class AnnotatedRepositoryWithoutPartOf(Repository):
    def special_method(self):
        pass


class Comment(Entity, part_of=Person):
    body: str | None = field(max_length=500, default=None)


class CommentRepository(Repository, part_of=Comment):
    def special_method(self):
        pass


class GenericUser(Aggregate):
    name: str | None = None


class GenericUserRepository(Repository, part_of=GenericUser):
    def special_method(self):
        pass


class User(Aggregate):
    name: str | None = None


class CustomUserRepository(Repository, part_of=User, database_type="UNKNOWN"):
    def special_method(self):
        pass


class UserMemoryRepository(Repository, part_of=User, database_type="memory"):
    def special_method(self):
        pass


class UserElasticRepository(Repository, part_of=User, database_type="elasticsearch"):
    def special_method(self):
        pass


# The repository lookup keys on the qualified name, so this class must be named
# `User` in this module, the same as the `User` above.
UserOnSecondaryDatabase = type(
    "User",
    (Aggregate,),
    {
        "__module__": __name__,
        "__annotations__": {"name": str | None},
        "name": None,
    },
    database="secondary",
)


class Account(Aggregate, event_sourced=True):
    name: str | None = None


class AccountRepository(Repository, part_of=Account):
    def find_active(self):
        return []


class AccountRepositoryWithoutPartOf(Repository):
    pass


class StateBasedAccount(Aggregate):
    name: str | None = None


class StateBasedAccountRepository(Repository, part_of=StateBasedAccount):
    def find_active(self):
        return []


class StateBasedAccountRepositoryWithStringPartOf(
    Repository, part_of="StateBasedAccount"
):
    def find_active(self):
        return []


class TestRepositoryInitialization:
    def test_that_base_repository_class_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError):
            Repository()

    def test_that_repository_can_be_instantiated(self, test_domain):
        repo = test_domain.repository_for(Person)
        assert repo is not None

    def test_that_base_repository_has_no_delete_or_remove_method(self):
        assert not hasattr(Repository, "delete")
        assert not hasattr(Repository, "remove")


class TestRepositoryRegistration:
    def test_that_repository_can_be_registered_with_domain(self, test_domain):
        test_domain.register(PersonRepository)

        assert (
            _fully_qualified_name(PersonRepository) in test_domain.registry.repositories
        )

    def test_that_repository_with_part_of_class_keyword_can_be_registered(
        self, test_domain
    ):
        test_domain.register(AnnotatedRepository)

        assert (
            _fully_qualified_name(AnnotatedRepository)
            in test_domain.registry.repositories
        )

    def test_that_repository_without_part_of_cannot_be_registered(self, test_domain):
        with pytest.raises(IncorrectUsageError):
            test_domain.register(AnnotatedRepositoryWithoutPartOf)

    def test_that_repository_can_be_retrieved_from_domain_by_its_part_of(
        self, test_domain
    ):
        test_domain.register(PersonRepository)

        assert isinstance(test_domain.repository_for(Person), PersonRepository)

    def test_that_fetching_an_unknown_repository_by_part_of_creates_one_automatically(
        self, test_domain
    ):
        repo = test_domain.repository_for(Person)
        assert repo.__class__.__name__ == "PersonRepository"

    def test_that_repositories_can_only_be_associated_with_an_aggregate(
        self, test_domain
    ):
        test_domain.register(Comment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CommentRepository)

        assert (
            exc.value.args[0]
            == "Repository `CommentRepository` can only be associated with an Aggregate"
        )

    def test_retrieving_custom_repository(self, test_domain):
        test_domain.register(GenericUser)
        test_domain.register(GenericUserRepository)

        assert isinstance(
            test_domain.repository_for(GenericUser), GenericUserRepository
        )
        assert (
            "ALL"
            in test_domain.databases._repositories[_fully_qualified_name(GenericUser)]
        )
        assert (
            test_domain.databases._repositories[_fully_qualified_name(GenericUser)][
                "ALL"
            ].__name__
            == "GenericUserRepository"
        )

    @pytest.mark.elasticsearch
    def test_retrieving_the_database_specific_repository(self, test_domain):
        test_domain.config["databases"]["secondary"] = {
            "provider": "elasticsearch",
            "database_uri": ELASTICSEARCH_URI,
        }
        test_domain._initialize()

        test_domain.register(User)
        test_domain.register(UserMemoryRepository)
        test_domain.register(UserElasticRepository)

        assert isinstance(test_domain.repository_for(User), UserMemoryRepository)

        # Registering `User` again on the ``secondary`` database selects that database's repository.
        test_domain.register(UserOnSecondaryDatabase)

        assert isinstance(
            test_domain.repository_for(UserOnSecondaryDatabase), UserElasticRepository
        )

    def test_init_rejects_a_repository_bound_to_an_unknown_database_type(
        self, test_domain
    ):
        test_domain.register(User)
        test_domain.register(CustomUserRepository)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0].startswith(
            "`CustomUserRepository` declares database_type `UNKNOWN`, which no "
            "registered database adapter provides. Use `ALL` or one of: "
        )


class TestRepositoryOnEventSourcedAggregate:
    def test_registering_a_repository_for_an_event_sourced_aggregate_raises(
        self, test_domain
    ):
        test_domain.register(Account)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(AccountRepository)

        assert exc.value.code == "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE"
        assert exc.value.location == "Domain.register"
        assert exc.value.args[0] == (
            "Repository `AccountRepository` cannot be associated with `Account`, "
            "which is an event-sourced aggregate. To add custom methods, "
            "subclass `BaseEventSourcedRepository` and register the subclass "
            "with `domain.register(<Repository>, part_of=Account)`."
        )

    def test_a_string_part_of_naming_an_event_sourced_aggregate_raises_at_init(
        self, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(string_part_of_repository.AccountRepository)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE"
        assert exc.value.location == "Domain.init"
        assert (
            "`AccountRepository` cannot be associated with `Account`"
            in (exc.value.args[0])
        )
        assert "`BaseEventSourcedRepository`" in exc.value.args[0]
        assert "`domain.register(<Repository>, part_of=Account)`" in exc.value.args[0]

    def test_a_repository_registered_before_the_aggregate_raises_at_init(
        self, test_domain
    ):
        """A repository registered before its aggregate becomes event-sourced raises at `init()`."""

        class Account(Aggregate):
            name: str | None = None

        class AccountRepository(Repository):
            def find_active(self):
                return []

        test_domain.register(AccountRepository, part_of=Account)
        test_domain.register(Account, event_sourced=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE"
        assert exc.value.location == "Domain.init"
        assert (
            "`AccountRepository` cannot be associated with `Account`"
            in (exc.value.args[0])
        )

    def test_an_auto_constructed_repository_is_not_refused(self, test_domain):
        test_domain.register(Account)

        repository_cls = repository_factory(
            AccountRepositoryWithoutPartOf,
            test_domain,
            part_of=Account,
            _auto_constructed=True,
        )

        assert repository_cls.meta_.part_of is Account

    def test_a_repository_for_a_state_based_aggregate_is_returned(self, test_domain):
        test_domain.register(StateBasedAccount)
        test_domain.register(StateBasedAccountRepository)

        test_domain.init(traverse=False)

        assert isinstance(
            test_domain.repository_for(StateBasedAccount), StateBasedAccountRepository
        )

    def test_a_string_part_of_naming_a_state_based_aggregate_is_returned(
        self, test_domain
    ):
        test_domain.register(StateBasedAccount)
        test_domain.register(StateBasedAccountRepositoryWithStringPartOf)

        test_domain.init(traverse=False)

        assert isinstance(
            test_domain.repository_for(StateBasedAccount),
            StateBasedAccountRepositoryWithStringPartOf,
        )

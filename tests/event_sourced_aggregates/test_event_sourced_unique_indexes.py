import pytest

from protean import Aggregate, Entity, Event, Index
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError
from protean.fields import field


def _register_account(test_domain, **opts):
    class Opened(Event, part_of="Account"):
        account_id: str

    class Account(Aggregate, **opts):
        email: str | None = field(max_length=50, default=None)
        phone: str | None = field(max_length=20, default=None)

        @apply
        def opened(self, event: Opened) -> None:
            self.id = event.account_id

    test_domain.register(Account)
    test_domain.register(Opened)
    return Account


class UniqueIndexOnAccount:
    class Account(
        Aggregate,
        event_sourced=True,
        indexes=[Index("email", unique=True)],
    ):
        email: str | None = field(max_length=50, default=None)


class UniqueIndexOnAbstractAccount:
    class Account(
        Aggregate,
        event_sourced=True,
        abstract=True,
        indexes=[Index("email", unique=True)],
    ):
        email: str | None = field(max_length=50, default=None)


class Customer(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=50, default=None)


class UniqueIndexOnEmail:
    class Account(Aggregate, event_sourced=True):
        emails: list["Email"] = field(default_factory=list)  # noqa: F821

    class Email(Entity, part_of=Account, indexes=[Index("address", unique=True)]):
        address: str | None = field(max_length=50, default=None)


class UniqueIndexOnAbstractEmail:
    class Account(Aggregate, event_sourced=True):
        email: str | None = field(max_length=50, default=None)

    class Email(
        Entity,
        part_of=Account,
        abstract=True,
        indexes=[Index("address", unique=True)],
    ):
        address: str | None = field(max_length=50, default=None)


class UniqueIndexOnNestedEmail:
    class Account(Aggregate, event_sourced=True):
        profile: "Profile | None" = None  # noqa: F821

    class Profile(Entity, part_of=Account):
        emails: list["Email"] = field(default_factory=list)  # noqa: F821

    class Email(Entity, part_of=Profile, indexes=[Index("address", unique=True)]):
        address: str | None = field(max_length=50, default=None)


class AccountWithIndexedEmails(Aggregate, event_sourced=True):
    emails: list["IndexedEmail"] = field(default_factory=list)


class IndexedEmail(
    Entity, part_of=AccountWithIndexedEmails, indexes=[Index("address")]
):
    address: str | None = field(max_length=50, default=None)


class CustomerWithEmails(Aggregate):
    emails: list["CustomerEmail"] = field(default_factory=list)


class CustomerEmail(
    Entity, part_of=CustomerWithEmails, indexes=[Index("address", unique=True)]
):
    address: str | None = field(max_length=50, default=None)


class TestUniqueIndexOnEventSourcedAggregate:
    def test_unique_index_raises_at_init(self, test_domain):
        _register_account(
            test_domain, event_sourced=True, indexes=[Index("email", unique=True)]
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Account` declares `Index('email', unique=True)`" in message
        assert "but `Account` is event-sourced" in message
        assert "cannot check a value across aggregates" in message

    def test_unique_index_after_non_unique_index_raises_at_init(self, test_domain):
        _register_account(
            test_domain,
            event_sourced=True,
            indexes=[Index("email"), Index("phone", unique=True)],
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Account` declares `Index('phone', unique=True)`" in str(exc.value)

    def test_unique_index_on_abstract_aggregate_raises_at_init(self, test_domain):
        test_domain.register(UniqueIndexOnAbstractAccount.Account, abstract=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Account` declares `Index('email', unique=True)`" in str(exc.value)

    def test_a_raw_index_is_refused_as_misplaced(self, test_domain):
        raw = Index.from_sql(
            "postgresql", "CREATE UNIQUE INDEX account_email ON account (email)"
        )

        with pytest.raises(IncorrectUsageError) as exc:
            _register_account(test_domain, event_sourced=True, indexes=[raw])

        assert "Declare raw SQL indexes in `indexes` on" in str(exc.value)
        assert "is event-sourced" not in str(exc.value)

    def test_check_reports_malformed_indexes_without_crashing(self, test_domain):
        _register_account(
            test_domain, event_sourced=True, indexes=Index("email", unique=True)
        )

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        elements = [error["element"] for error in result["errors"]]
        assert elements.count("_validate_indexes") == 1
        assert "_validate_event_sourced_unique_indexes" not in elements

    def test_composite_unique_index_names_every_field(self, test_domain):
        _register_account(
            test_domain,
            event_sourced=True,
            indexes=[Index("email", "phone", unique=True)],
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Index('email', 'phone', unique=True)`" in str(exc.value)

    def test_unique_index_via_class_keyword_raises_at_init(self, test_domain):
        test_domain.register(UniqueIndexOnAccount.Account)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Account` declares `Index('email', unique=True)`" in str(exc.value)

    def test_check_reports_unique_index_once(self, test_domain):
        _register_account(
            test_domain, event_sourced=True, indexes=[Index("email", unique=True)]
        )

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        errors = [
            error
            for error in result["errors"]
            if error["element"] == "_validate_event_sourced_unique_indexes"
        ]
        assert len(errors) == 1
        assert errors[0]["code"] == "IncorrectUsageError"
        assert (
            "`Account` declares `Index('email', unique=True)`" in (errors[0]["message"])
        )

    def test_non_unique_index_initializes(self, test_domain):
        Account = _register_account(
            test_domain, event_sourced=True, indexes=[Index("email")]
        )

        test_domain.init(traverse=False)

        assert Account.meta_.indexes == [Index("email")]

    def test_unique_index_on_non_event_sourced_aggregate_initializes(self, test_domain):
        test_domain.register(Customer)

        test_domain.init(traverse=False)

        assert Customer.meta_.indexes == [Index("email", unique=True)]

    def test_unknown_field_reports_before_unique_index(self, test_domain):
        _register_account(
            test_domain, event_sourced=True, indexes=[Index("missing", unique=True)]
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "missing" in str(exc.value)
        assert "event-sourced" not in str(exc.value)


class TestUniqueIndexOnEntityOfEventSourcedAggregate:
    def test_unique_index_on_entity_raises_at_init(self, test_domain):
        test_domain.register(UniqueIndexOnEmail.Account)
        test_domain.register(UniqueIndexOnEmail.Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Email` declares `Index('address', unique=True)`" in message
        assert "`Email` belongs to the event-sourced aggregate `Account`" in message

    def test_check_reports_unique_index_on_entity_once(self, test_domain):
        test_domain.register(UniqueIndexOnEmail.Account)
        test_domain.register(UniqueIndexOnEmail.Email)

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        errors = [
            error
            for error in result["errors"]
            if error["element"] == "_validate_event_sourced_unique_indexes"
        ]
        assert len(errors) == 1
        assert (
            "`Email` belongs to the event-sourced aggregate `Account`"
            in (errors[0]["message"])
        )

    def test_unique_index_on_abstract_entity_raises_at_init(self, test_domain):
        test_domain.register(UniqueIndexOnAbstractEmail.Account)
        test_domain.register(UniqueIndexOnAbstractEmail.Email, abstract=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email` belongs to the event-sourced aggregate `Account`" in str(
            exc.value
        )

    def test_unique_index_on_nested_entity_raises_at_init(self, test_domain):
        test_domain.register(UniqueIndexOnNestedEmail.Account)
        test_domain.register(UniqueIndexOnNestedEmail.Profile)
        test_domain.register(UniqueIndexOnNestedEmail.Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email` belongs to the event-sourced aggregate `Account`" in str(
            exc.value
        )

    def test_non_unique_index_on_entity_initializes(self, test_domain):
        test_domain.register(AccountWithIndexedEmails)
        test_domain.register(IndexedEmail)

        test_domain.init(traverse=False)

        assert IndexedEmail.meta_.indexes == [Index("address")]

    def test_unique_index_on_entity_of_non_event_sourced_aggregate_initializes(
        self, test_domain
    ):
        test_domain.register(CustomerWithEmails)
        test_domain.register(CustomerEmail)

        test_domain.init(traverse=False)

        assert CustomerEmail.meta_.indexes == [Index("address", unique=True)]

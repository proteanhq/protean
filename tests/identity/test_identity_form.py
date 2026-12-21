from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest

from protean import Aggregate, Event, UnitOfWork, apply
from protean.domain import Domain
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import Auto, Identifier, String, auto
from protean.utils import _to_identity_form

from .elements import Person


class Coded(Aggregate):
    ref: UUID = auto(identifier=True)
    code: UUID = auto()


class TextKeyed(Aggregate):
    ref: str = auto(identifier=True)
    account_key: str = auto()


class OldForm(Aggregate):
    ref = Auto(identifier=True)
    code = Auto()


class Ledger(Aggregate):
    balance: String(max_length=10)


class Book(Aggregate):
    ref: UUID = auto(identifier=True)


class OldFormBook(Aggregate):
    ref = Auto(identifier=True)


class TextBook(Aggregate):
    ref: str = auto(identifier=True)


class Catalogue(Aggregate):
    isbn = String(identifier=True, max_length=13)


class Opened(Event):
    account_id = Identifier()
    name = String()


class Account(Aggregate):
    name: String()

    @classmethod
    def open(cls, name: str) -> "Account":
        account = cls._create_new()
        account.raise_(Opened(account_id=str(account.id), name=name))
        return account

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.account_id
        self.name = event.name


@contextmanager
def _domain(identity_type: str, **config: str) -> Iterator[Domain]:
    """Yield an active domain, and close it after so its classes can register again."""
    domain = Domain(name="Test")
    domain.config["identity_type"] = identity_type
    domain.config.update(config)
    try:
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


@pytest.fixture
def uuid_domain():
    with _domain("uuid") as domain:
        yield domain


class TestAddedIdOnAUUIDDomain:
    @pytest.fixture(autouse=True)
    def register(self, uuid_domain):
        uuid_domain.register(Person)
        uuid_domain.register(Coded)
        uuid_domain.register(TextKeyed)
        uuid_domain.register(OldForm)
        uuid_domain.init(traverse=False)

    def test_upper_case_uuid_text_gives_the_same_uuid(self):
        provided = uuid4()

        person = Person(first_name="J", last_name="D", id=str(provided).upper())

        assert person.id == provided

    @pytest.mark.parametrize("value", ["not-a-uuid", 5])
    def test_a_value_that_is_no_uuid_raises(self, value):
        with pytest.raises(ValidationError) as exc:
            Person(first_name="J", last_name="D", id=value)

        assert "id" in exc.value.messages

    def test_uuid_auto_fields_hold_a_uuid(self):
        coded = Coded()

        assert type(coded.ref) is UUID
        assert type(coded.code) is UUID

    def test_str_auto_fields_hold_uuid_text(self):
        keyed = TextKeyed()

        assert type(keyed.ref) is str
        assert type(keyed.account_key) is str
        UUID(keyed.ref)
        UUID(keyed.account_key)

    def test_old_form_auto_fields_hold_text(self):
        old = OldForm()

        assert type(old.ref) is str
        assert type(old.code) is str


class TestAddedIdOnOtherDomains:
    def test_a_string_domain_turns_a_uuid_into_text(self):
        with _domain("string") as domain:
            domain.register(Person)
            provided = uuid4()

            person = Person(first_name="J", last_name="D", id=provided)

        assert person.id == str(provided)

    def test_an_integer_domain_generates_an_int(self):
        with _domain("integer") as domain:
            domain.register(Person)

            person = Person(first_name="J", last_name="D")

        assert type(person.id) is int


class TestFunctionStrategyOnAUUIDDomain:
    def _person(self, function):
        with _domain("uuid", identity_strategy="function") as domain:
            domain._identity_function = function
            domain.register(Person)
            return Person(first_name="J", last_name="D")

    def test_uuid_text_becomes_a_uuid(self):
        person = self._person(lambda: str(uuid4()))

        assert type(person.id) is UUID

    @pytest.mark.parametrize("value", ["abc", 5])
    def test_a_value_that_is_no_uuid_raises(self, value):
        with pytest.raises(ValidationError) as exc:
            self._person(lambda: value)

        assert "id" in exc.value.messages


class TestCreateNewOnAUUIDDomain:
    @pytest.fixture(autouse=True)
    def register(self, uuid_domain):
        for cls in (Ledger, Book, OldFormBook, TextBook, Catalogue):
            uuid_domain.register(cls, event_sourced=True)
        uuid_domain.init(traverse=False)

    def test_the_added_id_is_a_uuid(self):
        assert type(Ledger._create_new().id) is UUID

    def test_uuid_text_becomes_the_uuid(self):
        provided = uuid4()

        ledger = Ledger._create_new(id=str(provided))

        assert type(ledger.id) is UUID
        assert ledger.id == provided

    def test_text_that_is_no_uuid_raises(self):
        with pytest.raises(ValidationError) as exc:
            Ledger._create_new(id="abc")

        assert "id" in exc.value.messages

    def test_a_uuid_auto_identifier_turns_text_into_a_uuid(self):
        provided = uuid4()

        book = Book._create_new(ref=str(provided))

        assert type(book.ref) is UUID
        assert book.ref == provided

    def test_an_old_form_auto_identifier_is_text(self):
        assert type(OldFormBook._create_new().ref) is str

    def test_a_str_auto_identifier_is_uuid_text(self):
        ref = TextBook._create_new().ref

        assert type(ref) is str
        UUID(ref)

    def test_an_identifier_with_no_default_factory_gets_a_generated_value(self):
        assert type(Catalogue._create_new().isbn) is str

    def test_a_given_value_fails_the_identifier_field_validation(self):
        with pytest.raises(ValidationError) as exc:
            Catalogue._create_new(isbn="9" * 20)

        assert "isbn" in exc.value.messages


class TestToIdentityForm:
    def test_none_passes_on_a_uuid_domain(self, uuid_domain):
        assert _to_identity_form(None) is None

    def test_an_integer_domain_returns_the_value(self):
        provided = uuid4()
        with _domain("integer"):
            assert _to_identity_form(provided) is provided
            assert _to_identity_form("abc") == "abc"

    def test_a_string_domain_leaves_text(self):
        with _domain("string"):
            assert _to_identity_form("abc") == "abc"

    def test_no_active_domain_returns_the_value(self):
        assert _to_identity_form("abc") == "abc"


class TestEventSourcedAggregateOnAUUIDDomain:
    @pytest.fixture(autouse=True)
    def register(self, uuid_domain):
        uuid_domain.register(Account, event_sourced=True)
        uuid_domain.register(Opened, part_of=Account)
        uuid_domain.init(traverse=False)

    @pytest.fixture
    def saved(self, uuid_domain):
        repo = uuid_domain.repository_for(Account)
        account = Account.open("Ann")
        repo.add(account)
        return repo, account

    def test_an_apply_handler_sets_the_id_from_event_text(self):
        account = Account.open("Ann")

        assert type(account.id) is UUID

    def test_an_event_payload_holds_the_uuid_text(self):
        account = Account._create_new()

        event = Opened(account_id=account.id, name="Ann")

        assert event.to_dict()["account_id"] == str(account.id)

    def test_an_apply_handler_cannot_set_a_different_id(self):
        account = Account.open("Ann")

        with pytest.raises(InvalidOperationError):
            account.id = str(uuid4())

    def test_get_with_the_text_returns_the_aggregate(self, saved):
        repo, account = saved

        loaded = repo.get(str(account.id))

        assert type(loaded.id) is UUID
        assert loaded.id == account.id
        assert loaded.name == "Ann"

    def test_get_with_the_text_in_a_unit_of_work_returns_the_tracked_aggregate(
        self, saved
    ):
        repo, account = saved

        with UnitOfWork():
            by_uuid = repo.get(account.id)
            by_text = repo.get(str(account.id))

        assert by_text is by_uuid

    def test_get_with_text_that_is_no_uuid_raises(self, saved):
        repo, _ = saved

        with pytest.raises(ValidationError) as exc:
            repo.get("not-a-uuid")

        assert "id" in exc.value.messages

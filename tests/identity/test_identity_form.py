from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest

from protean import Aggregate, Event, UnitOfWork, apply
from protean.domain import Domain
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import Auto, String, auto, field
from protean.fields.resolved import identity_value
from protean.utils import _to_identity_form
from protean.utils.reflection import id_field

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
    balance: str | None = field(max_length=10, default=None)


class Book(Aggregate):
    ref: UUID = auto(identifier=True)


class OldFormBook(Aggregate):
    ref = Auto(identifier=True)


class TextBook(Aggregate):
    ref: str = auto(identifier=True)


class Catalogue(Aggregate):
    isbn: str = auto(
        identifier=True, max_length=13, error_messages={"max_length": "Too long"}
    )


class Tag(Aggregate):
    name = String(identifier=True)


class Journal(Aggregate):
    ref: str = field(identifier=True, max_length=50)


def next_invoice_ref() -> str:
    return "INV-1"


class Invoice(Aggregate):
    ref: str = field(identifier=True, default_factory=next_invoice_ref, max_length=50)


class Made(Event):
    ref: str | None = None


class Stamp(Aggregate):
    ref: UUID = auto(identifier=True)

    @classmethod
    def make(cls) -> "Stamp":
        stamp = cls._create_new()
        stamp.raise_(Made(ref=str(stamp.ref)))
        return stamp

    @apply
    def made(self, event: Made) -> None:
        self.ref = event.ref


class Minted(Event):
    ref: str | None = None


class FactoryStamp(Aggregate, event_sourced=True):
    ref: UUID = field(identifier=True, default_factory=uuid4)

    @classmethod
    def make(cls) -> "FactoryStamp":
        stamp = cls._create_new()
        stamp.raise_(Minted(ref=str(stamp.ref)))
        return stamp

    @apply
    def minted(self, event: Minted) -> None:
        self.ref = event.ref


class Opened(Event):
    account_id: str | None = None
    name: str | None = None


class Closed(Event):
    account_id: UUID | None = None


class Account(Aggregate, event_sourced=True):
    name: str | None = None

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

    def test_setting_a_set_id_to_text_that_is_no_uuid_raises(self):
        person = Person(first_name="J", last_name="D")

        with pytest.raises(InvalidOperationError):
            person.id = "not-a-uuid"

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


class TestDecoratorRegisteredAggregateOnAUUIDDomain:
    @pytest.fixture
    def widget_cls(self, uuid_domain):
        @uuid_domain.aggregate
        class Widget:
            name: str | None = field(max_length=50, default=None)

        uuid_domain.init(traverse=False)
        return Widget

    def test_uuid_text_becomes_the_uuid(self, widget_cls):
        provided = uuid4()

        widget = widget_cls(name="x", id=str(provided))

        assert type(widget.id) is UUID
        assert widget.id == provided

    @pytest.mark.parametrize("value", ["not-a-uuid", 5])
    def test_a_value_that_is_no_uuid_raises(self, widget_cls, value):
        with pytest.raises(ValidationError) as exc:
            widget_cls(name="x", id=value)

        assert "id" in exc.value.messages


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
        for cls in (Ledger, Book, OldFormBook, TextBook, Catalogue, Tag):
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
        assert type(Tag._create_new().name) is str

    def test_a_generated_value_fails_the_identifier_field_validation(self):
        with pytest.raises(ValidationError) as exc:
            Catalogue._create_new()

        assert exc.value.messages == {"isbn": ["Too long"]}

    def test_a_given_value_fails_the_identifier_field_validation(self):
        with pytest.raises(ValidationError) as exc:
            Catalogue._create_new(isbn="9" * 20)

        assert exc.value.messages == {"isbn": ["Too long"]}


class TestCreateNewWithAFieldIdentifier:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        for cls in (Journal, Invoice, Ledger, Tag):
            test_domain.register(cls, event_sourced=True)
        test_domain.init(traverse=False)

    def test_no_default_factory_and_no_value_raises_naming_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Journal._create_new()

        assert exc.value.messages == {"ref": ["is required"]}

    def test_a_given_value_is_kept(self):
        assert Journal._create_new(ref="L-1").ref == "L-1"

    def test_the_default_factory_value_is_used(self):
        assert Invoice._create_new().ref == "INV-1"

    def test_the_added_id_is_still_generated(self):
        assert Ledger._create_new().id

    def test_an_old_form_identifier_is_still_generated(self):
        assert Tag._create_new().name


class TestCreateNewWithADeclaredUUIDIdentifier:
    @pytest.fixture(autouse=True)
    def register(self, uuid_domain):
        uuid_domain.register(Stamp, event_sourced=True)
        uuid_domain.register(Made, part_of=Stamp)
        uuid_domain.init(traverse=False)

    def test_a_generated_identity_is_a_uuid(self):
        assert type(Stamp._create_new().ref) is UUID

    def test_an_apply_handler_sets_the_identity_from_event_text(self):
        stamp = Stamp.make()

        assert type(stamp.ref) is UUID


class TestCreateNewWithAUUIDFactoryOnAStringDomain:
    @pytest.fixture(autouse=True)
    def register(self):
        with _domain("string") as domain:
            domain.register(FactoryStamp)
            domain.register(Minted, part_of=FactoryStamp)
            domain.init(traverse=False)
            yield

    def test_the_default_factory_identity_is_a_uuid(self):
        assert type(FactoryStamp._create_new().ref) is UUID

    def test_an_apply_handler_sets_the_identity_from_event_text(self):
        assert type(FactoryStamp.make().ref) is UUID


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

    @pytest.mark.no_test_domain
    def test_no_active_domain_returns_the_value(self):
        assert _to_identity_form("abc") == "abc"


class TestIdentityValue:
    def test_none_passes_for_a_uuid_identifier(self, uuid_domain):
        uuid_domain.register(Stamp, event_sourced=True)

        assert identity_value(id_field(Stamp), None) is None

    @pytest.mark.parametrize("value", [10**31, 5, b"0" * 16])
    def test_a_value_that_is_neither_text_nor_a_uuid_raises(self, uuid_domain, value):
        uuid_domain.register(Stamp, event_sourced=True)

        with pytest.raises(ValidationError) as exc:
            identity_value(id_field(Stamp), value)

        assert "ref" in exc.value.messages


class TestEventSourcedAggregateOnAUUIDDomain:
    @pytest.fixture(autouse=True)
    def register(self, uuid_domain):
        uuid_domain.register(Account)
        uuid_domain.register(Opened, part_of=Account)
        uuid_domain.register(Closed, part_of=Account)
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

        event = Closed(account_id=account.id)

        assert event.to_dict()["account_id"] == str(account.id)

    def test_an_apply_handler_cannot_set_a_different_id(self):
        account = Account.open("Ann")

        with pytest.raises(InvalidOperationError, match="cannot be changed"):
            account.raise_(Opened(account_id=str(uuid4()), name="Ann"))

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

    def test_the_event_store_loads_by_upper_case_text(self, uuid_domain, saved):
        _, account = saved

        loaded = uuid_domain.event_store.load_aggregate(
            Account, str(account.id).upper()
        )

        assert loaded is not None
        assert loaded.id == account.id

    def test_a_snapshot_is_created_by_upper_case_text(self, uuid_domain, saved):
        _, account = saved

        assert uuid_domain.create_snapshot(Account, str(account.id).upper()) is True


class Badge(Aggregate):
    code: UUID = field(identifier=True, choices=[UUID(int=1), UUID(int=2)])


class TestUUIDIdentifierWithChoices:
    @pytest.fixture(autouse=True)
    def badge(self, test_domain):
        test_domain.register(Badge)
        test_domain.init(traverse=False)
        return Badge(code=UUID(int=1))

    def test_assigning_the_text_of_the_held_value_keeps_the_uuid(self, badge):
        badge.code = str(UUID(int=1))

        assert badge.code == UUID(int=1)
        assert type(badge.code) is UUID

    def test_assigning_the_text_of_another_choice_raises(self, badge):
        with pytest.raises(InvalidOperationError):
            badge.code = str(UUID(int=2))

        assert badge.code == UUID(int=1)

    @pytest.mark.parametrize("identifier", ["junk", 3])
    def test_get_refuses_a_value_that_is_no_uuid(self, test_domain, identifier):
        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Badge).get(identifier)

        assert list(exc.value.messages) == ["code"]

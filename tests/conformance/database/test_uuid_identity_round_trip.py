from uuid import UUID, uuid4

import pytest

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.port.database import DatabaseCapabilities


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)
    title: str | None = field(max_length=50, default=None)


class Ticket(Aggregate):
    ref: str = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)


class Voucher(Aggregate):
    ref: UUID = field(identifier=True)
    label: str | None = field(max_length=50, default=None)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestUUIDIdentityRoundTrip:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        # The column types are built when the schema is created, after this.
        test_domain.config["identity_type"] = "uuid"
        test_domain.register(Account)
        test_domain.register(Book)
        test_domain.register(Ticket)
        test_domain.init(traverse=False)

    @pytest.fixture
    def saved(self, db, test_domain):
        repo = test_domain.repository_for(Account)
        account = Account(name="Ann")
        repo.add(account)
        return repo, account

    def test_get_with_the_uuid_loads_a_uuid(self, saved):
        repo, account = saved

        loaded = repo.get(account.id)

        assert type(loaded.id) is UUID
        assert loaded.id == account.id

    def test_get_with_the_text_returns_the_row(self, saved):
        repo, account = saved

        loaded = repo.get(str(account.id))

        assert loaded.id == account.id
        assert loaded.name == "Ann"

    def test_get_or_none_with_the_text_returns_the_row(self, saved):
        repo, account = saved

        loaded = repo.get_or_none(str(account.id))

        assert loaded is not None
        assert loaded.id == account.id

    def test_get_with_text_that_is_no_uuid_raises(self, saved):
        repo, _ = saved

        with pytest.raises(ValidationError) as exc:
            repo.get("not-a-uuid")

        assert "id" in exc.value.messages

    @pytest.mark.requires(DatabaseCapabilities.FILTER)
    def test_only_id_gives_a_uuid(self, saved):
        repo, account = saved

        records = repo.query.only("id").all().items

        assert len(records) == 1
        assert type(records[0].id) is UUID
        assert records[0].id == account.id

    def test_a_string_identifier_keeps_its_text(self, test_domain):
        repo = test_domain.repository_for(Book)
        repo.add(Book(isbn="9780134494166", title="T"))

        loaded = repo.get("9780134494166")
        record = repo.query.only("isbn").all().first

        assert loaded.isbn == "9780134494166"
        assert record.isbn == "9780134494166"

    def test_an_auto_identifier_reads_as_text(self, test_domain):
        repo = test_domain.repository_for(Ticket)
        ticket = Ticket(title="T")
        repo.add(ticket)

        record = repo.query.only("ref").all().first

        assert type(record.ref) is str
        assert record.ref == ticket.ref


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize("identity_type", ["uuid", "string"])
class TestDeclaredUUIDIdentifier:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, identity_type):
        test_domain.config["identity_type"] = identity_type
        test_domain.register(Voucher)
        test_domain.init(traverse=False)

    def test_get_with_the_text_and_only_give_a_uuid(self, test_domain):
        repo = test_domain.repository_for(Voucher)
        ref = uuid4()
        repo.add(Voucher(ref=ref, label="V"))

        loaded = repo.get(str(ref))
        record = repo.query.only("ref").all().first

        assert type(loaded.ref) is UUID
        assert loaded.ref == ref
        assert type(record.ref) is UUID
        assert record.ref == ref

    def test_get_with_text_that_is_no_uuid_raises(self, test_domain):
        repo = test_domain.repository_for(Voucher)
        repo.add(Voucher(ref=uuid4(), label="V"))

        with pytest.raises(ValidationError) as exc:
            repo.get("not-a-uuid")

        assert "ref" in exc.value.messages

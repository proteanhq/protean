"""A command left to the engine gets an outbox row when the engine reads it from the broker."""

import logging

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, Event, UnitOfWork
from protean.core import unit_of_work
from protean.core.aggregate import apply
from protean.exceptions import TransactionError, ValidationError
from protean.fields import field
from protean.server import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from protean.utils.outbox import Outbox, reconcile_outbox
from protean.utils.processing import Priority, processing_priority


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=20)
    title: str

    def add(self) -> None:
        self.raise_(BookAdded(isbn=self.isbn))


class BookAdded(Event, part_of=Book, published=True):
    isbn: str


class AddBook(Command, part_of=Book):
    isbn: str = field(identifier=True)
    title: str


class BookCommandHandler(CommandHandler, part_of=Book):
    handled: list[str] = []

    @handle(AddBook)
    def add(self, command: AddBook) -> str:
        self.handled.append(command.title)
        return command.title


class EventStoreHandler(CommandHandler, part_of=Book, subscription_type="event_store"):
    @handle(AddBook)
    def add(self, command: AddBook) -> None: ...


class Opened(Event, part_of="Account"):
    account_id: str


class Account(Aggregate, event_sourced=True):
    account_id: str = field(identifier=True, max_length=50)

    @classmethod
    def open(cls, account_id: str) -> "Account":
        account = cls(account_id=account_id)
        account.raise_(Opened(account_id=account_id))
        return account

    @apply
    def opened(self, event: Opened) -> None:
        self.account_id = event.account_id


@pytest.fixture(autouse=True)
def reset_handled():
    BookCommandHandler.handled.clear()


def _init(
    domain: Domain,
    *elements: type,
    subscription_type: str = "stream",
    command_processing: str = "async",
    outbox: bool = True,
) -> Domain:
    domain.config["server"]["default_subscription_type"] = subscription_type
    domain.config["outbox"]["enabled"] = outbox
    domain.config["command_processing"] = command_processing
    domain.config["event_processing"] = "async"
    for element in elements or (Book, BookAdded, AddBook, BookCommandHandler):
        domain.register(element)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def library(test_domain):
    return _init(test_domain)


def _rows(domain: Domain, provider: str = "default") -> list[Outbox]:
    return domain._get_outbox_repo(provider).query.all().items


def _command_rows(domain: Domain) -> list[Outbox]:
    return [row for row in _rows(domain) if row.metadata_.domain.kind == "COMMAND"]


def _stored(domain: Domain) -> list[str]:
    messages = domain.event_store.read("test::book:command")
    return [message.data["title"] for message in messages]


class TestOutsideAUnitOfWork:
    def test_the_row_carries_the_command(self, library):
        position = library.process(AddBook(isbn="1", title="Dune"))

        (row,) = _rows(library)
        (message,) = library.event_store.read("test::book:command")
        assert position == 0
        assert row.message_id == message.metadata.headers.id
        assert row.stream_name == "test::book:command-1"
        assert row.stream_category == "test::book:command"
        assert row.metadata_.domain.stream_category == "test::book:command"
        assert row.type == AddBook.__type__
        assert row.data == {"isbn": "1", "title": "Dune"}
        assert row.target_broker == "default"
        assert row.correlation_id == message.metadata.domain.correlation_id
        assert BookCommandHandler.handled == []

    def test_a_row_that_cannot_be_saved_fails_the_call(self, library, monkeypatch):
        def fail(rows):
            raise RuntimeError("outbox is down")

        monkeypatch.setattr(unit_of_work, "_save_outbox_rows", fail)

        with pytest.raises(TransactionError, match="outbox is down"):
            library.process(AddBook(isbn="1", title="Dune"))

        assert _rows(library) == []

    def test_the_active_domain_context_stays_open(self, library):
        ended = []
        library.teardown_domain_context(ended.append)

        with library.domain_context():
            library.process(AddBook(isbn="1", title="Dune"))
            assert ended == []

        assert ended == [None]
        assert len(_rows(library)) == 1


class TestInsideAUnitOfWork:
    def test_the_row_is_saved_by_the_commit(self, library):
        with UnitOfWork():
            library.process(AddBook(isbn="1", title="Dune"))
            assert _rows(library) == []

        assert [row.data["title"] for row in _rows(library)] == ["Dune"]

    def test_a_rollback_leaves_no_row(self, library):
        with pytest.raises(RuntimeError), UnitOfWork():
            library.process(AddBook(isbn="1", title="Dune"))
            raise RuntimeError("caller failed")

        assert _rows(library) == []

    def test_a_command_rolled_back_is_not_saved_by_the_next_commit(self, library):
        uow = UnitOfWork()
        uow.start()
        library.process(AddBook(isbn="1", title="Dune"))
        uow.rollback()

        with uow:
            library.process(AddBook(isbn="2", title="Emma"))

        assert [row.data["title"] for row in _rows(library)] == ["Emma"]

    def test_the_rows_follow_the_events_of_the_commit(self, library):
        with UnitOfWork():
            library.process(AddBook(isbn="1", title="Dune"))
            library.process(AddBook(isbn="2", title="Emma"))
            book = Book(isbn="3", title="Ulysses")
            book.add()
            library.repository_for(Book).add(book)

        rows = sorted(_rows(library), key=lambda row: row.sequence_number)
        assert [row.sequence_number for row in rows] == [0, 1, 2]
        assert [row.data["isbn"] for row in rows] == ["3", "1", "2"]


class TestPriority:
    def test_the_priority_of_the_command_is_kept(self, library):
        library.process(AddBook(isbn="1", title="Dune"), priority=Priority.BULK)

        (row,) = _rows(library)
        assert row.priority == Priority.BULK
        assert row.metadata_.domain.priority == Priority.BULK

    def test_the_context_priority_applies_without_one(self, library):
        with processing_priority(Priority.LOW):
            library.process(AddBook(isbn="1", title="Dune"))

        assert [row.priority for row in _rows(library)] == [Priority.LOW]

    def test_the_priority_of_the_commit_does_not_replace_it(self, library):
        with processing_priority(Priority.LOW), UnitOfWork():
            library.process(AddBook(isbn="1", title="Dune"), priority=Priority.HIGH)

        assert [row.priority for row in _rows(library)] == [Priority.HIGH]


class TestNoRow:
    def test_synchronous_processing(self, library):
        result = library.process(AddBook(isbn="1", title="Dune"), asynchronous=False)

        assert result == "Dune"
        assert BookCommandHandler.handled == ["Dune"]
        assert _rows(library) == []

    def test_a_deferred_command_of_a_sync_domain(self, test_domain):
        _init(test_domain, command_processing="sync")

        with UnitOfWork():
            test_domain.process(AddBook(isbn="1", title="Dune"), asynchronous=True)

        assert BookCommandHandler.handled == ["Dune"]
        assert _rows(test_domain) == []

    def test_an_event_store_default(self, test_domain):
        _init(test_domain, subscription_type="event_store", outbox=False)

        assert test_domain.process(AddBook(isbn="1", title="Dune")) == 0
        assert _stored(test_domain) == ["Dune"]
        assert not test_domain.has_outbox

    def test_a_handler_that_reads_the_event_store(self, test_domain):
        _init(test_domain, Book, BookAdded, AddBook, EventStoreHandler)

        test_domain.process(AddBook(isbn="1", title="Dune"))

        assert _stored(test_domain) == ["Dune"]
        assert _rows(test_domain) == []

    def test_a_synchronous_command_with_no_handler(self, test_domain):
        _init(test_domain, Book, BookAdded, AddBook)

        test_domain.process(AddBook(isbn="1", title="Dune"), asynchronous=False)

        assert _rows(test_domain) == []


class ProjectionProfileHandler(
    CommandHandler, part_of=Book, subscription_profile="projection"
):
    @handle(AddBook)
    def add(self, command: AddBook) -> None: ...


class TestTheTypeOfTheSubscription:
    @pytest.mark.parametrize(
        "subscriptions",
        [
            {},
            {"BookCommandHandler": {"subscription_type": "event_store"}},
            {"BookCommandHandler": {"profile": "projection"}},
            {"Commands:test::book:command": {"subscription_type": "event_store"}},
        ],
    )
    @pytest.mark.parametrize(
        "handler", [BookCommandHandler, EventStoreHandler, ProjectionProfileHandler]
    )
    def test_a_row_is_written_when_the_engine_reads_the_broker(
        self, test_domain, subscriptions, handler
    ):
        test_domain.config["server"]["subscriptions"] = subscriptions
        _init(test_domain, Book, BookAdded, AddBook, handler)

        test_domain.process(AddBook(isbn="1", title="Dune"))

        engine = Engine(test_domain, test_mode=True)
        subscription = engine._subscriptions["commands:test::book:command"]
        reads_the_broker = isinstance(subscription, StreamSubscription)
        assert len(_rows(test_domain)) == int(reads_the_broker)

    @pytest.mark.parametrize("command_processing", ["async", "sync"])
    def test_the_server_default_decides_with_no_handler(
        self, test_domain, command_processing
    ):
        _init(
            test_domain, Book, BookAdded, AddBook, command_processing=command_processing
        )

        test_domain.process(AddBook(isbn="1", title="Dune"), asynchronous=True)

        assert len(_rows(test_domain)) == 1

    def test_a_second_init_resolves_the_type_again(self, test_domain):
        _init(test_domain, Book, BookAdded, AddBook)
        test_domain.process(AddBook(isbn="1", title="Dune"))
        assert len(_rows(test_domain)) == 1

        test_domain.register(EventStoreHandler)
        test_domain.init(traverse=False)
        test_domain.process(AddBook(isbn="2", title="Emma"))

        # ``init`` replaces the memory adapters, so only the second command is left.
        assert _stored(test_domain) == ["Emma"]
        assert _rows(test_domain) == []


class TestRouting:
    def test_external_brokers_get_no_row(self, test_domain):
        test_domain.config["brokers"]["partner"] = {"provider": "inline"}
        test_domain.config["outbox"]["external_brokers"] = ["partner"]
        _init(test_domain)

        with UnitOfWork():
            test_domain.process(AddBook(isbn="1", title="Dune"))
            book = Book(isbn="2", title="Emma")
            book.add()
            test_domain.repository_for(Book).add(book)

        assert [row.target_broker for row in _command_rows(test_domain)] == ["default"]
        assert {row.target_broker for row in _rows(test_domain)} == {
            "default",
            "partner",
        }

    def test_the_row_goes_to_the_provider_of_the_aggregate(self, test_domain):
        class Report(Aggregate, database="reporting"):
            name: str

        class CreateReport(Command, part_of=Report):
            name: str

        test_domain.config["databases"]["reporting"] = {"provider": "memory"}
        _init(test_domain, Report, CreateReport)

        with UnitOfWork():
            test_domain.process(CreateReport(name="Loans"))

        assert _rows(test_domain) == []
        assert [row.data["name"] for row in _rows(test_domain, "reporting")] == [
            "Loans"
        ]

    def test_the_row_joins_the_provider_that_the_transaction_writes(self, test_domain):
        class Report(Aggregate, database="reporting"):
            name: str

        class CreateReport(Command, part_of=Report):
            name: str

        test_domain.config["databases"]["reporting"] = {"provider": "memory"}
        _init(test_domain, Book, Report, CreateReport)

        with UnitOfWork() as uow:
            test_domain.repository_for(Book).add(Book(isbn="1", title="Dune"))
            test_domain.process(CreateReport(name="Loans"))
            assert set(uow._sessions) == {"default"}

        assert [row.data["name"] for row in _rows(test_domain)] == ["Loans"]
        assert _rows(test_domain, "reporting") == []

    def test_a_partitioned_command_stays_with_its_aggregate(self, test_domain):
        class Report(Aggregate, database="reporting"):
            name: str

        class CreateReport(Command, part_of=Report):
            name: str

        class ReportHandler(CommandHandler, part_of=Report, sequential_by="name"):
            @handle(CreateReport)
            def create(self, command: CreateReport) -> None: ...

        test_domain.config["databases"]["reporting"] = {"provider": "memory"}
        _init(test_domain, Book, Report, CreateReport, ReportHandler)

        with UnitOfWork():
            test_domain.repository_for(Book).add(Book(isbn="1", title="Dune"))
            test_domain.process(CreateReport(name="Loans"))

        assert _rows(test_domain) == []
        assert [row.partition_key for row in _rows(test_domain, "reporting")] == [
            "Loans"
        ]


class SequentialHandler(CommandHandler, part_of=Book, sequential_by="isbn"):
    @handle(AddBook)
    def add(self, command: AddBook) -> None: ...


class TestSequentialBy:
    @pytest.fixture
    def sequential(self, test_domain):
        return _init(test_domain, Book, BookAdded, AddBook, SequentialHandler)

    def test_the_row_carries_the_partition_key(self, sequential):
        sequential.process(AddBook(isbn="978", title="Dune"))

        assert [row.partition_key for row in _rows(sequential)] == ["978"]

    def test_an_invalid_key_is_refused_before_the_command_is_stored(self, sequential):
        with pytest.raises(ValidationError, match="Invalid `sequential_by` key"):
            sequential.process(AddBook(isbn="97:8", title="Dune"))

        assert _stored(sequential) == []
        assert _rows(sequential) == []


@pytest.mark.no_test_domain
def test_a_unit_of_work_of_another_domain_saves_no_row_of_this_one():
    shop = Domain(name="Shop")
    library = Domain(name="Test")
    try:
        shop.init(traverse=False)
        _init(library)

        with shop.domain_context():
            with UnitOfWork():
                with library.domain_context():
                    library.process(AddBook(isbn="1", title="Dune"))
                    outbox = library._get_outbox_repo("default")._dao.outside_uow()
                    assert outbox.query.all().items == []
            with pytest.raises(RuntimeError), UnitOfWork():
                with library.domain_context():
                    library.process(AddBook(isbn="2", title="Emma"))
                raise RuntimeError("caller failed")

        with library.domain_context():
            assert [row.data["title"] for row in _rows(library)] == ["Dune"]
    finally:
        library.close()
        shop.close()


@pytest.mark.no_test_domain
def test_a_row_lost_after_the_commit_of_another_domain_is_logged(monkeypatch, caplog):
    shop = Domain(name="Shop")
    library = Domain(name="Test")

    def fail(rows):
        if rows:
            raise RuntimeError("database is down")

    try:
        shop.init(traverse=False)
        _init(library)
        monkeypatch.setattr(unit_of_work, "_save_outbox_rows", fail)

        with shop.domain_context(), caplog.at_level(logging.ERROR), UnitOfWork():
            with library.domain_context():
                library.process(AddBook(isbn="1", title="Dune"))

        with library.domain_context():
            (message,) = library.event_store.read("test::book:command")
        (record,) = [r for r in caplog.records if r.msg == "uow.queued_commands_lost"]
        assert record.command_ids == [message.metadata.headers.id]
    finally:
        library.close()
        shop.close()


class TestADatabaseCommitThatFailsAfterTheAppend:
    """The memory event store keeps the events, so the commit does not raise."""

    @pytest.fixture
    def bank(self, test_domain):
        return _init(
            test_domain, Account, Opened, Book, BookAdded, AddBook, BookCommandHandler
        )

    @staticmethod
    def _open_account_and_add_a_book() -> None:
        with UnitOfWork():
            current_domain.repository_for(Account).add(Account.open("A1"))
            current_domain.process(AddBook(isbn="1", title="Dune"))

    def test_reconciliation_rebuilds_event_rows_only(self, bank):
        with pytest.raises(RuntimeError), UnitOfWork():
            bank.process(AddBook(isbn="1", title="Dune"))
            raise RuntimeError("caller failed")
        bank.repository_for(Account).add(Account.open("A1"))
        repo = bank._get_outbox_repo("default")
        for row in _rows(bank):
            repo._dao.delete(row)
        assert _rows(bank) == []

        reconcile_outbox(bank, "default")

        assert _stored(bank) == ["Dune"]
        assert [row.type for row in _rows(bank)] == [Opened.__type__]

    def test_the_command_row_is_saved_again(self, bank, monkeypatch):
        save_outbox_rows = unit_of_work._save_outbox_rows
        failures = [RuntimeError("connection lost")]

        def fail_once(rows):
            if failures:
                raise failures.pop()
            save_outbox_rows(rows)

        monkeypatch.setattr(unit_of_work, "_save_outbox_rows", fail_once)

        self._open_account_and_add_a_book()

        assert [row.data["title"] for row in _command_rows(bank)] == ["Dune"]

    def test_a_row_that_one_database_committed_is_not_saved_in_another(
        self, test_domain, monkeypatch
    ):
        class LedgerOpened(Event, part_of="Ledger"):
            ledger_id: str

        class Ledger(Aggregate, event_sourced=True, database="ledgers"):
            ledger_id: str = field(identifier=True, max_length=50)

            @apply
            def opened(self, event: LedgerOpened) -> None:
                self.ledger_id = event.ledger_id

        class Report(Aggregate, database="reporting"):
            name: str

        class CreateReport(Command, part_of=Report):
            name: str

        for name in ("ledgers", "reporting"):
            test_domain.config["databases"][name] = {"provider": "memory"}
        _init(test_domain, Account, Opened, Ledger, LedgerOpened, Report, CreateReport)

        def fail(session):
            raise RuntimeError("connection lost")

        # ``default`` commits before ``ledgers``.
        monkeypatch.setattr(test_domain.databases["ledgers"], "_commit", fail)

        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("A1"))
            ledger = Ledger(ledger_id="L1")
            ledger.raise_(LedgerOpened(ledger_id="L1"))
            test_domain.repository_for(Ledger).add(ledger)
            test_domain.process(CreateReport(name="Loans"))

        assert [row.data["name"] for row in _command_rows(test_domain)] == ["Loans"]
        assert _rows(test_domain, "reporting") == []

    def test_a_second_failure_is_logged_with_the_command_id(
        self, bank, monkeypatch, caplog
    ):
        def fail(rows):
            raise RuntimeError("database is down")

        monkeypatch.setattr(unit_of_work, "_save_outbox_rows", fail)

        with caplog.at_level(logging.ERROR):
            self._open_account_and_add_a_book()

        (message,) = bank.event_store.read("test::book:command")
        (record,) = [r for r in caplog.records if r.msg == "uow.queued_commands_lost"]
        assert record.command_ids == [message.metadata.headers.id]
        assert _rows(bank) == []

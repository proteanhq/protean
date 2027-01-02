"""``process()`` refuses an async command that no outbox would take to its stream handler."""

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, UnitOfWork
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.utils.mixins import handle

pytestmark = pytest.mark.no_test_domain

COMMANDS = "shop::book:command"
SYNC = {"event_processing": "sync", "command_processing": "sync"}


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=50)


class AddBook(Command, part_of=Book):
    isbn: str = field(identifier=True, max_length=50)


ran: list[str] = []


@pytest.fixture(autouse=True)
def forget_runs():
    ran.clear()


def handler(**options) -> type:
    class BookCommandHandler(CommandHandler, part_of=Book, **options):
        @handle(AddBook)
        def add(self, command: AddBook) -> str:
            ran.append(command.isbn)
            return command.isbn

    return BookCommandHandler


@pytest.fixture
def start():
    domains = []

    def _start(config: dict, *elements: type) -> Domain:
        domain = Domain(name="Shop", config=config)
        for element in (Book, AddBook, *elements):
            domain.register(element)
        domain.init(traverse=False)
        domains.append(domain)
        return domain

    yield _start
    for domain in domains:
        domain.close()


def stored(domain: Domain) -> list[str]:
    return [message.data["isbn"] for message in domain.event_store.read(COMMANDS)]


OFF = {"outbox": {"enabled": False}}


def test_an_async_command_for_a_stream_handler_is_refused_and_not_stored(start):
    domain = start(SYNC | OFF, handler(subscription_type="stream"))

    with domain.domain_context():
        with pytest.raises(ConfigurationError) as error:
            domain.process(
                AddBook(isbn="1"), asynchronous=True, idempotency_key="add-1"
            )
        assert stored(domain) == []

        # The refused call records no idempotency key, so the command still runs.
        assert domain.process(AddBook(isbn="1"), idempotency_key="add-1") == "1"

    assert str(error.value).startswith(
        "`AddBook` cannot be processed asynchronously: its handler "
        "`BookCommandHandler` uses a stream subscription (the handler's "
        "`subscription_type`), and the outbox is off"
    )
    assert ran == ["1"]


def test_the_refusal_holds_inside_a_unit_of_work(start):
    domain = start(SYNC | OFF, handler(subscription_type="stream"))

    with domain.domain_context():
        with UnitOfWork(), pytest.raises(ConfigurationError):
            domain.process(AddBook(isbn="1"), asynchronous=True)
        assert stored(domain) == []

    assert ran == []


def test_a_command_with_no_local_handler_is_refused_under_a_stream_default(start):
    config = {"command_processing": "async", "server": {}} | OFF
    config["server"] = {"default_subscription_type": "stream"}
    domain = start(config)

    with domain.domain_context():
        with pytest.raises(
            ConfigurationError,
            match="the engine reads it through a stream subscription "
            r"\(`server.default_subscription_type`\)",
        ):
            domain.process(AddBook(isbn="1"))
        assert stored(domain) == []


def test_a_sync_command_for_a_stream_handler_runs(start):
    domain = start(SYNC | OFF, handler(subscription_type="stream"))

    with domain.domain_context():
        assert domain.process(AddBook(isbn="1")) == "1"

    assert ran == ["1"]


def test_an_async_command_for_an_event_store_handler_is_stored(start):
    domain = start({"command_processing": "async"} | OFF, handler())

    with domain.domain_context():
        domain.process(AddBook(isbn="1"))
        assert stored(domain) == ["1"]

    assert ran == []


def test_an_async_command_is_stored_and_queued_with_the_outbox_on(start):
    domain = start(
        {"command_processing": "async", "outbox": {"enabled": True}},
        handler(subscription_type="stream"),
    )

    with domain.domain_context():
        domain.process(AddBook(isbn="1"))
        assert stored(domain) == ["1"]
        rows = domain._get_outbox_repo("default").find_unprocessed()

    assert [row.stream_name for row in rows] == [f"{COMMANDS}-1"]

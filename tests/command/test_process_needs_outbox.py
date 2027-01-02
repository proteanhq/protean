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


class RemoveBook(Command, part_of=Book):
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
STREAM_DEFAULT = {"server": {"default_subscription_type": "stream"}}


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
        "`AddBook` cannot be processed asynchronously: a stream subscription reads "
        "its stream category `shop::book:command`, and the outbox is off"
    )
    assert (
        "Set `[outbox] enabled = true`, process the command with "
        '`asynchronous=False`, or set `subscription_type = "event_store"` on '
        "`BookCommandHandler`."
    ) in str(error.value)
    assert "It costs outbox tables" in str(error.value)
    assert ran == ["1"]


def test_the_refusal_holds_inside_a_unit_of_work(start):
    domain = start(SYNC | OFF, handler(subscription_type="stream"))

    with domain.domain_context():
        with UnitOfWork(), pytest.raises(ConfigurationError):
            domain.process(AddBook(isbn="1"), asynchronous=True)
        assert stored(domain) == []

    assert ran == []


def test_a_command_with_no_local_handler_is_refused_under_a_stream_default(start):
    domain = start({"command_processing": "async"} | OFF | STREAM_DEFAULT)

    with domain.domain_context():
        with pytest.raises(ConfigurationError) as error:
            domain.process(AddBook(isbn="1"))
        assert stored(domain) == []

    message = str(error.value)
    assert "(`server.default_subscription_type`)" in message
    # Without a handler here, a synchronous call would store a command that no
    # process runs.
    assert "asynchronous=False" not in message
    assert 'under `[server.subscriptions."Commands:shop::book:command"]`' in message


def test_a_sync_domain_with_no_local_handler_refuses_an_async_command(start):
    domain = start(SYNC | OFF | STREAM_DEFAULT)

    with domain.domain_context():
        with pytest.raises(ConfigurationError):
            domain.process(AddBook(isbn="1"), asynchronous=True)
        assert stored(domain) == []


def test_the_section_that_the_error_names_clears_it(start):
    section = {"Commands:shop::book:command": {"subscription_type": "event_store"}}
    config = {"command_processing": "async"} | OFF
    config["server"] = STREAM_DEFAULT["server"] | {"subscriptions": section}
    domain = start(config)

    with domain.domain_context():
        domain.process(AddBook(isbn="1"))
        assert stored(domain) == ["1"]


def test_the_error_names_the_handler_that_chose_the_subscription(start):
    class Remover(CommandHandler, part_of=Book):
        @handle(RemoveBook)
        def remove(self, command: RemoveBook) -> None: ...

    domain = start(SYNC | OFF, RemoveBook, handler(subscription_type="stream"), Remover)

    with domain.domain_context(), pytest.raises(ConfigurationError) as error:
        domain.process(RemoveBook(isbn="1"), asynchronous=True)

    message = str(error.value)
    assert message.startswith("`RemoveBook` cannot be processed asynchronously")
    assert (
        "`BookCommandHandler` is the first command handler registered for that "
        "category and chose the subscription (the handler's `subscription_type`)."
    ) in message
    assert "`Remover`" not in message


def test_a_command_with_no_handler_beside_one_that_has_one(start):
    domain = start(SYNC | OFF, RemoveBook, handler(subscription_type="stream"))

    with domain.domain_context(), pytest.raises(ConfigurationError) as error:
        domain.process(RemoveBook(isbn="1"), asynchronous=True)

    assert "asynchronous=False" not in str(error.value)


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

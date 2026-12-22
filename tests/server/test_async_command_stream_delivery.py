"""An asynchronous command reaches its handler through Redis Streams.

These tests need a running Redis instance and the ``--redis`` pytest flag.
"""

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    UnitOfWork,
)
from protean.exceptions import DuplicateCommandError
from protean.fields import field
from protean.server import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
)
from protean.server.subscription.partitioned_stream_subscription import (
    PartitionedStreamSubscription,
)
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message
from protean.utils.globals import g
from protean.utils.idempotency import ACCEPTED, SUCCESS
from protean.utils.mixins import handle
from protean.utils.outbox import OutboxStatus
from protean.utils.processing import Priority, current_priority
from tests.shared import REDIS_URI

pytestmark = pytest.mark.redis

COMMANDS = "test::book:command"


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=20)
    title: str


class AddBook(Command, part_of=Book):
    isbn: str = field(identifier=True)
    title: str


handled: list[str] = []
priorities: list[int] = []


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add(self, command: AddBook) -> str:
        handled.append(command.title)
        priorities.append(current_priority())
        return command.title


class SequentialHandler(CommandHandler, part_of=Book, sequential_by="isbn"):
    @handle(AddBook)
    def add(self, command: AddBook) -> None:
        handled.append(command.title)


@pytest.fixture(autouse=True)
def reset():
    handled.clear()
    priorities.clear()


def _init(
    domain: Domain,
    handler: type = BookCommandHandler,
    subscription_type: str = "stream",
) -> Domain:
    domain.config["command_processing"] = "async"
    domain.config["event_processing"] = "async"
    domain.config["server"]["default_subscription_type"] = subscription_type
    # The engine's test mode can stop before a second partition discovery at the
    # default heartbeat, and the first one runs before the outbox publishes.
    domain.config["server"]["partitioning"] = {
        "heartbeat_interval_seconds": 0.05,
        "poll_interval_seconds": 0.05,
    }
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": f"{REDIS_URI}/0",
        "TTL": 300,
    }
    for element in (Book, AddBook, handler):
        domain.register(element)
    domain.init(traverse=False)
    return domain


def _run_engine(domain: Domain) -> Engine:
    engine = Engine(domain, test_mode=True)
    engine.run()
    assert engine.exit_code == 0
    return engine


def _command_subscription(engine: Engine) -> object:
    return engine._subscriptions[f"commands:{COMMANDS}"]


@pytest.mark.parametrize(
    "subscription_type, subscription_cls",
    [("stream", StreamSubscription), ("event_store", EventStoreSubscription)],
)
def test_the_handler_runs_once(test_domain, subscription_type, subscription_cls):
    """The server handles an asynchronous command under every subscription type (#2954)."""
    _init(test_domain, subscription_type=subscription_type)

    test_domain.process(AddBook(isbn="1", title="Dune"), asynchronous=True)

    engine = _run_engine(test_domain)
    _run_engine(test_domain)
    assert type(_command_subscription(engine)) is subscription_cls
    assert handled == ["Dune"]


def test_only_a_committed_command_is_delivered(test_domain):
    _init(test_domain)

    with pytest.raises(RuntimeError), UnitOfWork():
        test_domain.process(AddBook(isbn="1", title="Dune"))
        raise RuntimeError("caller failed")
    with UnitOfWork():
        test_domain.process(AddBook(isbn="2", title="Emma"))

    _run_engine(test_domain)
    assert handled == ["Emma"]


def test_a_synchronous_command_is_not_handled_again(test_domain):
    _init(test_domain)

    result = test_domain.process(AddBook(isbn="1", title="Dune"), asynchronous=False)

    _run_engine(test_domain)
    assert result == "Dune"
    assert handled == ["Dune"]


@pytest.mark.parametrize(
    "priority, stream",
    [(Priority.BULK, f"{COMMANDS}:backfill"), (Priority.HIGH, COMMANDS)],
)
def test_the_priority_picks_the_lane_and_reaches_the_handler(
    test_domain, priority, stream
):
    test_domain.config["server"]["priority_lanes"] = {"enabled": True, "threshold": 0}
    _init(test_domain)

    client = test_domain.brokers["default"].get_connection()

    test_domain.process(AddBook(isbn="1", title="Dune"), priority=priority)

    _run_engine(test_domain)
    # The subscription trims entries it has handled, so the length can be 0.
    assert client.xinfo_stream(stream)["entries-added"] == 1
    assert handled == ["Dune"]
    assert priorities == [priority]


def test_a_sequential_handler_reads_the_partition_stream(test_domain):
    _init(test_domain, handler=SequentialHandler)
    client = test_domain.brokers["default"].get_connection()

    test_domain.process(AddBook(isbn="978", title="Dune"))

    engine = _run_engine(test_domain)
    assert isinstance(_command_subscription(engine), PartitionedStreamSubscription)
    assert client.xlen(f"{COMMANDS}:978") == 1
    assert handled == ["Dune"]


class TestIdempotencyKey:
    @pytest.fixture(params=[BookCommandHandler, SequentialHandler])
    def library(self, request, test_domain):
        test_domain.config["idempotency"]["redis_url"] = f"{REDIS_URI}/5"
        test_domain._idempotency_store = None
        _init(test_domain, handler=request.param)
        yield test_domain
        test_domain.idempotency_store.flush()

    def test_the_key_becomes_a_success_once_handled(self, library):
        position = library.process(
            AddBook(isbn="1", title="Dune"), idempotency_key="add-1"
        )
        accepted = library.idempotency_store.check("add-1")

        _run_engine(library)

        assert accepted == {"status": ACCEPTED, "result": position}
        assert library.idempotency_store.check("add-1") == {
            "status": SUCCESS,
            "result": position,
        }
        with pytest.raises(DuplicateCommandError):
            library.process(
                AddBook(isbn="1", title="Dune"),
                idempotency_key="add-1",
                raise_on_duplicate=True,
            )

    def test_a_second_delivery_does_not_run_the_handler(self, library):
        library.process(AddBook(isbn="1", title="Dune"), idempotency_key="add-1")
        _run_engine(library)

        (row,) = library._get_outbox_repo("default").query.all().items
        assert row.status == OutboxStatus.PUBLISHED.value
        stream = f"{COMMANDS}:1" if row.partition_key else COMMANDS
        library.brokers["default"].publish(
            stream, Message(data=row.data, metadata=row.metadata_).to_dict()
        )
        _run_engine(library)

        assert handled == ["Dune"]

    def test_a_rollback_leaves_the_key_unrecorded(self, library):
        with pytest.raises(RuntimeError), UnitOfWork():
            library.process(AddBook(isbn="1", title="Dune"), idempotency_key="add-1")
            raise RuntimeError("caller failed")

        assert library.idempotency_store.check("add-1") is None

        library.process(AddBook(isbn="1", title="Dune"), idempotency_key="add-1")
        _run_engine(library)
        assert handled == ["Dune"]


def test_every_handler_of_an_event_with_a_key_runs(test_domain):
    class BookAdded(Event, part_of=Book):
        isbn: str

    class Shelf(EventHandler, part_of=Book):
        @handle(BookAdded)
        def shelve(self, event: BookAdded) -> None:
            handled.append("shelf")

    class Mailer(EventHandler, part_of=Book):
        @handle(BookAdded)
        def mail(self, event: BookAdded) -> None:
            handled.append("mailer")

    test_domain.config["idempotency"]["redis_url"] = f"{REDIS_URI}/5"
    test_domain._idempotency_store = None
    for element in (BookAdded, Shelf, Mailer):
        test_domain.register(element)
    _init(test_domain)

    book = Book(isbn="1", title="Dune")
    book.raise_(BookAdded(isbn="1"))
    message = Message.from_domain_object(book._events[0]).to_dict()
    message["metadata"]["headers"]["idempotency_key"] = "event-1"
    test_domain.brokers["default"].publish("test::book", message)

    _run_engine(test_domain)

    assert sorted(handled) == ["mailer", "shelf"]
    assert test_domain.idempotency_store.check("event-1") is None


def test_a_handler_that_issues_a_command_has_it_delivered(test_domain):
    class RetitleBook(Command, part_of=Book):
        isbn: str = field(identifier=True)

    class ChainedHandler(CommandHandler, part_of=Book):
        @handle(RetitleBook)
        def retitle(self, command: RetitleBook) -> None:
            handled.append("retitle")
            test_domain.process(AddBook(isbn=command.isbn, title="Dune"))

        @handle(AddBook)
        def add(self, command: AddBook) -> None:
            handled.append(command.title)
            causes.append(g.message_in_context.metadata.domain.causation_id)

    causes: list[str | None] = []
    test_domain.register(RetitleBook)
    _init(test_domain, handler=ChainedHandler)

    test_domain.process(RetitleBook(isbn="1"))

    _run_engine(test_domain)
    first, _ = test_domain.event_store.read(COMMANDS)
    assert handled == ["retitle", "Dune"]
    assert causes == [first.metadata.headers.id]

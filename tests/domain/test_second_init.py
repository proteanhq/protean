"""The log records and the behaviour when ``init()`` replaces generated classes."""

import asyncio
import logging
from collections.abc import Iterator

import pytest

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
)
from protean.core.projector import on
from protean.fields import auto
from protean.server import Engine
from protean.server.outbox_processor import OutboxProcessor
from protean.utils import DomainObjects, fqn
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from protean.utils.outbox import OutboxStatus

pytestmark = pytest.mark.no_test_domain

STREAM = "deliveries"


class Book(Aggregate):
    title: str

    def announce(self) -> None:
        self.raise_(BookAdded(book_id=self.id, title=self.title))


class BookAdded(Event, part_of=Book):
    book_id: str
    title: str


class BookHandler(EventHandler, part_of=Book):
    @handle(BookAdded)
    def on_added(self, event: BookAdded) -> None:
        pass


class Magazine(Aggregate, fact_events=True):
    title: str


class Shelving(ProcessManager, stream_categories=["book"]):
    book_id: str | None = None

    @handle(BookAdded, start=True, correlate="book_id")
    def on_added(self, event: BookAdded) -> None:
        self.book_id = event.book_id


class Delivery(Aggregate):
    reference: str


class RecordDelivery(Subscriber, stream=STREAM, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.repository_for(Delivery).add(
            Delivery(reference=payload["reference"])
        )


class BookCount(Projection):
    book_id: str = auto(identifier=True)
    total: int = 0


class CountBooks(
    Projector, projector_for=BookCount, aggregates=[Book], idempotent=True
):
    @on(BookAdded)
    def on_added(self, event: BookAdded) -> None:
        pass


@pytest.fixture
def domain() -> Iterator[Domain]:
    domain = Domain(name="Library")
    yield domain
    domain.close()


def _enable_outbox(domain: Domain) -> None:
    domain.config["server"]["default_subscription_type"] = "stream"


def _register(domain: Domain, *elements: type) -> None:
    for element in elements:
        domain.register(element)


def _replacement_logs(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "protean.domain.registry"
        and r.levelno == level
        and "Replacing Element" in r.getMessage()
    ]


def _init_twice(domain: Domain, caplog: pytest.LogCaptureFixture) -> None:
    domain.init(traverse=False)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="protean.domain.registry"):
        domain.init(traverse=False)


def _assert_replaced_quietly(
    caplog: pytest.LogCaptureFixture, *class_names: str
) -> None:
    """Check that each named class was replaced, and that no replacement warned."""
    assert _replacement_logs(caplog, logging.WARNING) == []
    replaced = _replacement_logs(caplog, logging.DEBUG)
    for name in class_names:
        assert any(f".{name}`" in message for message in replaced), name


class TestOutbox:
    def test_second_init_logs_no_warning(self, domain, caplog):
        _enable_outbox(domain)
        _register(domain, Book, BookAdded, BookHandler)

        _init_twice(domain, caplog)

        _assert_replaced_quietly(caplog, "DefaultOutbox", "DefaultOutboxRepository")

    def test_rows_are_written_and_processed_after_a_second_init(self, domain):
        _enable_outbox(domain)
        _register(domain, Book, BookAdded, BookHandler)
        domain.init(traverse=False)
        domain.init(traverse=False)

        with domain.domain_context():
            book = Book(title="Dune")
            book.announce()
            domain.repository_for(Book).add(book)

            outbox_repo = domain._get_outbox_repo("default")
            rows = outbox_repo.find_unprocessed()
            assert [row.type for row in rows] == [BookAdded.__type__]

            async def process() -> int:
                processor = OutboxProcessor(
                    Engine(domain=domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                return await processor.process_batch(rows)

            assert asyncio.run(process()) == 1
            published = domain.brokers["default"].read(
                Book.meta_.stream_category, "readers", 10
            )
            assert [message["data"] for _, message in published] == [
                {"book_id": book.id, "title": "Dune"}
            ]
            assert outbox_repo.get(rows[0].id).status == OutboxStatus.PUBLISHED.value

    def test_each_repository_uses_the_provider_of_the_second_init(self, domain, caplog):
        domain.config["databases"]["other"] = {"provider": "memory"}
        _enable_outbox(domain)
        _register(domain, Book, BookAdded, BookHandler)
        domain.init(traverse=False)
        first = {name: domain.databases[name] for name in ("default", "other")}
        caplog.clear()

        with caplog.at_level(logging.DEBUG, logger="protean.domain.registry"):
            domain.init(traverse=False)

        _assert_replaced_quietly(caplog, "DefaultOutbox", "OtherOutbox")
        for name, first_provider in first.items():
            provider = domain.databases[name]
            assert provider is not first_provider
            with domain.domain_context():
                assert domain._get_outbox_repo(name)._provider is provider


class TestProcessedMessages:
    def test_second_init_with_an_idempotent_subscriber_logs_no_warning(
        self, domain, caplog
    ):
        _register(domain, Delivery, RecordDelivery)

        _init_twice(domain, caplog)

        _assert_replaced_quietly(
            caplog, "DefaultProcessedMessage", "DefaultProcessedMessageRepository"
        )

    def test_second_init_with_an_idempotent_projector_logs_no_warning(
        self, domain, caplog
    ):
        _register(domain, Book, BookAdded, BookCount, CountBooks)

        _init_twice(domain, caplog)

        _assert_replaced_quietly(
            caplog, "DefaultProcessedMessage", "DefaultProcessedMessageRepository"
        )

    def test_a_redelivered_payload_is_applied_once_after_a_second_init(self, domain):
        _register(domain, Delivery, RecordDelivery)
        domain.init(traverse=False)
        domain.init(traverse=False)
        payload = {
            "reference": "r-1",
            "metadata": {"headers": {"id": "courier::parcel-1"}},
        }

        with domain.domain_context():
            marker_repo = domain._get_processed_message_repo("default")
            assert marker_repo._provider is domain.databases["default"]

            for _ in range(2):
                engine = Engine(domain=domain, test_mode=True)
                assert asyncio.run(
                    engine.handle_broker_message(
                        RecordDelivery, payload, message_id="broker-1", stream=STREAM
                    )
                )

            deliveries = domain.repository_for(Delivery)._dao.query.all().items
            assert [d.reference for d in deliveries] == ["r-1"]


def _name_collision_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "protean.domain.infrastructure" and r.levelno == logging.WARNING
    ]


class TestDatabasesThatGenerateTheSameClassName:
    def test_one_init_logs_a_warning_that_names_both_databases(self, domain, caplog):
        domain.config["databases"]["my_db"] = {"provider": "memory"}
        domain.config["databases"]["MyDb"] = {"provider": "memory"}
        _enable_outbox(domain)
        _register(domain, Book, BookAdded, BookHandler)

        domain.init(traverse=False)

        assert _name_collision_logs(caplog) == [
            (
                "Databases `my_db` and `MyDb` both generate the class name `MyDbOutbox`, "
                "so the registry keeps only the class of `MyDb`. Rename one of the "
                "databases."
            )
        ]

    @pytest.mark.parametrize(
        "other",
        [
            {"other": {"provider": "memory"}},
            {"MyDb": {"provider": "memory", "managed": False}},
        ],
        ids=["different class name", "unmanaged database"],
    )
    def test_no_warning_without_a_collision(self, domain, caplog, other):
        domain.config["databases"]["my_db"] = {"provider": "memory"}
        domain.config["databases"].update(other)
        _enable_outbox(domain)
        _register(domain, Book, BookAdded, BookHandler)

        domain.init(traverse=False)
        domain.init(traverse=False)

        assert "my_db" in domain._infrastructure.outbox_repos
        assert _name_collision_logs(caplog) == []


def test_generated_events_are_replaced_without_a_warning(domain, caplog):
    _register(domain, Book, BookAdded, Magazine, Shelving)

    _init_twice(domain, caplog)

    _assert_replaced_quietly(caplog, "MagazineFactEvent", "_ShelvingTransition")


def _shelf_class() -> type[Aggregate]:
    class Shelf(Aggregate):
        label: str | None = None

    return Shelf


def test_replacing_a_user_element_still_warns(domain, caplog):
    first, second = _shelf_class(), _shelf_class()
    assert fqn(first) == fqn(second)
    _enable_outbox(domain)
    _register(domain, Book, BookAdded, BookHandler, first)
    domain.init(traverse=False)
    caplog.clear()

    with caplog.at_level(logging.WARNING, logger="protean.domain.registry"):
        domain.register(second)
        domain.init(traverse=False)

    assert _replacement_logs(caplog, logging.WARNING) == [
        f"Replacing Element `{fqn(first)}` in the registry with a different class object"
    ]
    record = domain.registry._elements[DomainObjects.AGGREGATE.value][fqn(first)]
    assert record.cls is second

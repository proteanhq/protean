# These tests cover decisions 3, 4 and 8 of the partition-per-key ADR
# (docs/adr/0028-partition-per-key-sequential-processing.md) on the publishing
# side.

import logging

import pytest

from protean import Aggregate, Event
from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain
from protean.fields import field
from protean.port.broker import BrokerCapabilities
from protean.server import Engine
from protean.server.outbox_processor import OutboxProcessor
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox, OutboxStatus


class RecordingBroker:
    """Fake broker that records what it is asked to publish.

    Only the Redis broker partitions streams, so this stands in for it.
    """

    def __init__(self, name: str, capabilities: BrokerCapabilities) -> None:
        self.name = name
        self.capabilities = capabilities
        self.published: list[tuple[str, dict]] = []
        self.recorded_partitions: list[tuple[str, str]] = []

    def publish(self, stream: str, message: dict) -> str:
        self.published.append((stream, message))
        return "broker-msg-id"

    def _record_partition(self, category: str, key: str) -> None:
        if getattr(self, "raise_on_record", False):
            raise RuntimeError("index write boom")
        self.recorded_partitions.append((category, key))


class Order(Aggregate):
    client_id: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    client_id: str | None = field(max_length=50, default=None)


def _make_domain(name, lanes_enabled=False, threshold=0, backfill_suffix="backfill"):
    config = {
        "outbox": {"enabled": True},
        "server": {
            "default_subscription_type": "stream",
            "priority_lanes": {
                "enabled": lanes_enabled,
                "threshold": threshold,
                "backfill_suffix": backfill_suffix,
            },
        },
    }
    domain = Domain(name=name, config=config)
    domain.register(Order)
    domain.register(OrderPlaced)
    domain.init(traverse=False)
    return domain


def _outbox_row(msg_id, partition_key=None, priority=0, stream_category="test::order"):
    headers = MessageHeaders(id=msg_id, type="OrderPlaced", stream="test::order-1")
    metadata = Metadata(
        headers=headers, domain=DomainMeta(stream_category=stream_category)
    )
    return Outbox.create_message(
        message_id=msg_id,
        stream_name="test::order-1",
        message_type="OrderPlaced",
        data={"order_id": "o-1", "client_id": "client-1"},
        metadata=metadata,
        priority=priority,
        partition_key=partition_key,
    )


@pytest.mark.database
class TestPartitionRouting:
    @pytest.mark.asyncio
    async def test_partition_key_routes_to_partition_stream(self):
        domain = _make_domain("RoutePart")
        try:
            processor = OutboxProcessor(
                Engine(domain, test_mode=True), "default", "default"
            )
            broker = RecordingBroker("default", BrokerCapabilities.STREAM_PARTITIONING)
            processor.broker = broker

            with domain.domain_context():
                success, error = await processor._publish_message(
                    _outbox_row("m1", partition_key="client-1")
                )
        finally:
            domain.close()

        assert success is True and error is None
        assert broker.published[0][0] == "test::order:client-1"

    @pytest.mark.asyncio
    async def test_partition_composes_with_backfill_lane(self):
        domain = _make_domain("RouteBackfill", lanes_enabled=True, threshold=0)
        try:
            processor = OutboxProcessor(
                Engine(domain, test_mode=True), "default", "default"
            )
            broker = RecordingBroker("default", BrokerCapabilities.STREAM_PARTITIONING)
            processor.broker = broker

            with domain.domain_context():
                # A priority below the threshold routes to the backfill lane, whose
                # suffix follows the partition segment.
                await processor._publish_message(
                    _outbox_row("m2", partition_key="client-1", priority=-50)
                )
        finally:
            domain.close()

        assert broker.published[0][0] == "test::order:client-1:backfill"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "partition_key, capability, is_external",
        [
            (None, BrokerCapabilities.STREAM_PARTITIONING, False),
            # The broker lacks STREAM_PARTITIONING, so the key does not change the route.
            ("client-1", BrokerCapabilities.RELIABLE_MESSAGING, False),
            # Registration checks sequential_by against the internal outbox broker
            # only, so partition routing is internal only. An external processor
            # publishes to the base category even on a partitioning broker. No
            # handler opted the external stream into partitioning.
            ("client-1", BrokerCapabilities.STREAM_PARTITIONING, True),
        ],
        ids=["no_partition_key", "non_partitioning_broker", "external_processor"],
    )
    async def test_routes_to_base_category_without_an_index_write(
        self, partition_key, capability, is_external
    ):
        domain = _make_domain("RouteBase")
        try:
            processor = OutboxProcessor(
                Engine(domain, test_mode=True),
                "default",
                "default",
                is_external=is_external,
            )
            broker = RecordingBroker("default", capability)
            processor.broker = broker

            with domain.domain_context():
                await processor._publish_message(
                    _outbox_row("m3", partition_key=partition_key)
                )
        finally:
            domain.close()

        assert broker.published[0][0] == "test::order"
        assert broker.recorded_partitions == []


@pytest.mark.database
class TestAbandonBackstop:
    @pytest.mark.asyncio
    async def test_invalid_key_is_abandoned_not_retried(self):
        domain = _make_domain("Abandon")
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")

                # Building the row directly skips the unit of work's key validation,
                # as a corrupt or legacy row would.
                row = _outbox_row("bad-1", partition_key="has:colon")
                with UnitOfWork():
                    outbox_repo.add(row)
                row_id = row.id

                processor = OutboxProcessor(
                    Engine(domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                # The backstop runs only on a partitioning broker.
                processor.broker = RecordingBroker(
                    "default", BrokerCapabilities.STREAM_PARTITIONING
                )

                result = await processor._process_single_message(row)

                assert result is False
                refetched = outbox_repo.get(row_id)
                assert refetched.status == OutboxStatus.ABANDONED.value
                assert "Invalid partition key" in refetched.last_error["message"]
                assert refetched.last_error["reason"] == "Invalid partition key"
                assert processor.broker.published == []
        finally:
            domain.close()

    @pytest.mark.asyncio
    async def test_empty_string_key_is_abandoned_not_published(self):
        # ``invalid_partition_key_reason`` rejects an empty key as it rejects one
        # with a colon. An empty key is also falsy, like the ``None`` of an
        # unpartitioned row. The backstop still abandons a row with an empty key.
        domain = _make_domain("AbandonEmpty")
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")

                row = _outbox_row("bad-empty", partition_key="")
                with UnitOfWork():
                    outbox_repo.add(row)
                row_id = row.id

                processor = OutboxProcessor(
                    Engine(domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                processor.broker = RecordingBroker(
                    "default", BrokerCapabilities.STREAM_PARTITIONING
                )

                result = await processor._process_single_message(row)

                assert result is False
                refetched = outbox_repo.get(row_id)
                assert refetched.status == OutboxStatus.ABANDONED.value
                assert "Invalid partition key" in refetched.last_error["message"]
                assert processor.broker.published == []
        finally:
            domain.close()

    @pytest.mark.asyncio
    async def test_invalid_key_on_non_partitioning_broker_is_not_abandoned(self):
        # The backstop runs only when the broker partitions. On a
        # non-partitioning broker the invalid key does not change the route, so
        # the row publishes to the base category.
        domain = _make_domain("AbandonNoCap")
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")

                row = _outbox_row("bad-2", partition_key="has:colon")
                with UnitOfWork():
                    outbox_repo.add(row)
                row_id = row.id

                processor = OutboxProcessor(
                    Engine(domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                broker = RecordingBroker(
                    "default", BrokerCapabilities.RELIABLE_MESSAGING
                )
                processor.broker = broker

                result = await processor._process_single_message(row)

                assert result is True
                refetched = outbox_repo.get(row_id)
                assert refetched.status == OutboxStatus.PUBLISHED.value
                assert broker.published[0][0] == "test::order"
        finally:
            domain.close()

    @pytest.mark.asyncio
    async def test_abandon_failure_returns_false_does_not_propagate(self, caplog):
        # The abandon transaction can fail when the row was deleted between the
        # claim and the backstop, or on an optimistic-concurrency conflict with a
        # reclaimed row. The backstop catches the error and returns False, so one
        # bad row cannot stop the rest of the batch in process_batch. The row is
        # never stored, so the abandon's reload fails as it would for a row
        # deleted after the claim.
        domain = _make_domain("AbandonRaises")

        try:
            with domain.domain_context():
                processor = OutboxProcessor(
                    Engine(domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                processor.broker = RecordingBroker(
                    "default", BrokerCapabilities.STREAM_PARTITIONING
                )

                row = _outbox_row("bad-3", partition_key="has:colon")
                with caplog.at_level(
                    logging.ERROR, logger="protean.server.outbox_processor"
                ):
                    result = await processor._process_single_message(row)

                assert result is False
                assert any(
                    r.getMessage() == "outbox.invalid_partition_key_abandon_failed"
                    for r in caplog.records
                )
                assert processor.broker.published == []
        finally:
            domain.close()

    @pytest.mark.asyncio
    async def test_valid_key_on_partitioning_broker_publishes(self):
        domain = _make_domain("BackstopValid")
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")

                row = _outbox_row("good-1", partition_key="client-1")
                with UnitOfWork():
                    outbox_repo.add(row)
                row_id = row.id

                processor = OutboxProcessor(
                    Engine(domain, test_mode=True), "default", "default"
                )
                await processor.initialize()
                broker = RecordingBroker(
                    "default", BrokerCapabilities.STREAM_PARTITIONING
                )
                processor.broker = broker

                result = await processor._process_single_message(row)

                assert result is True
                refetched = outbox_repo.get(row_id)
                assert refetched.status == OutboxStatus.PUBLISHED.value
                assert broker.published[0][0] == "test::order:client-1"
        finally:
            domain.close()


# The publisher records each partition key in the index (decision 7 in
# docs/adr/0028-partition-per-key-sequential-processing.md). The partitioned
# consumer finds partitions only through this index. The consumer removes cold
# keys from the index. The publisher keeps no per-process cache on purpose. The
# consumer can remove a key between two publishes of it. A cache would skip the
# second index write, and the consumer would never find the key. Every publish
# records its key, which SADD makes idempotent. A failed record fails the
# publish, so the row retries.
@pytest.mark.database
class TestPartitionIndexWrite:
    @pytest.mark.asyncio
    async def test_every_partitioned_publish_records_no_cache(self):
        domain = _make_domain("IdxNoCache")
        try:
            processor = OutboxProcessor(
                Engine(domain, test_mode=True), "default", "default"
            )
            broker = RecordingBroker("default", BrokerCapabilities.STREAM_PARTITIONING)
            processor.broker = broker

            with domain.domain_context():
                await processor._publish_message(_outbox_row("m1", partition_key="c1"))
                await processor._publish_message(_outbox_row("m2", partition_key="c1"))
                await processor._publish_message(_outbox_row("m3", partition_key="c2"))
        finally:
            domain.close()

        assert broker.recorded_partitions == [
            ("test::order", "c1"),
            ("test::order", "c1"),
            ("test::order", "c2"),
        ]

    @pytest.mark.asyncio
    async def test_index_write_failure_fails_publish(self):
        # The consumer never finds a message on a partition stream that the
        # index lacks.
        domain = _make_domain("IdxFail")
        try:
            processor = OutboxProcessor(
                Engine(domain, test_mode=True), "default", "default"
            )
            broker = RecordingBroker("default", BrokerCapabilities.STREAM_PARTITIONING)
            broker.raise_on_record = True
            processor.broker = broker

            with domain.domain_context():
                success, error = await processor._publish_message(
                    _outbox_row("m1", partition_key="client-1")
                )
        finally:
            domain.close()

        assert success is False
        assert error is not None
        assert broker.published == []

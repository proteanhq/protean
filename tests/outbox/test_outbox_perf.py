"""Statement counts and shapes of the outbox poll path.

The ``database`` marker runs these tests only against a SQL provider, such as
``protean test --sqlite`` or ``--postgresql``, where the emitted statements are
visible. Counts and shapes are deterministic, so the tests measure no time.
"""

from datetime import UTC, datetime, timedelta

import pytest

from protean.integrations.pytest import (
    assert_no_overfetch,
    assert_no_subquery_wrap,
    assert_query_count,
)
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox, OutboxRepository, OutboxStatus


class OutboxRepositoryForOutbox(OutboxRepository, part_of=Outbox):
    pass


@pytest.fixture(autouse=True)
def setup_outbox_domain(test_domain):
    test_domain.register(Outbox)
    test_domain.register(OutboxRepositoryForOutbox)
    test_domain.init(traverse=False)
    return test_domain


@pytest.fixture
def sample_metadata():
    return Metadata(
        headers=MessageHeaders(
            id="perf-id",
            type="TestEvent",
            time=datetime.now(UTC),
            stream="perf-stream",
        ),
        domain=DomainMeta(
            fqn="test.TestEvent",
            kind="event",
            origin_stream="perf-aggregate-123",
            version="1.0",
            sequence_id="1",
        ),
    )


def _seed(test_domain, sample_metadata):
    repo = test_domain.repository_for(Outbox)

    for i in range(5):
        msg = Outbox.create_message(
            message_id=f"pending-{i}",
            stream_name=f"stream-{i}",
            message_type="TestEvent",
            data={"index": i},
            metadata=sample_metadata,
            priority=i,
        )
        repo.add(msg)

    for i in range(3):
        msg = Outbox.create_message(
            message_id=f"failed-{i}",
            stream_name=f"failed-stream-{i}",
            message_type="FailedEvent",
            data={"index": i},
            metadata=sample_metadata,
            priority=i + 10,
        )
        msg.status = OutboxStatus.FAILED.value
        msg.retry_count = 1
        msg.next_retry_at = datetime.now(UTC) - timedelta(minutes=5)
        repo.add(msg)

    for i in range(4):
        msg = Outbox.create_message(
            message_id=f"published-{i}",
            stream_name=f"published-stream-{i}",
            message_type="PublishedEvent",
            data={"index": i},
            metadata=sample_metadata,
            priority=i + 20,
        )
        msg.status = OutboxStatus.PUBLISHED.value
        msg.published_at = datetime.now(UTC) - timedelta(days=30)
        repo.add(msg)

    for i in range(2):
        msg = Outbox.create_message(
            message_id=f"abandoned-{i}",
            stream_name=f"abandoned-stream-{i}",
            message_type="AbandonedEvent",
            data={"index": i},
            metadata=sample_metadata,
            priority=i + 30,
        )
        msg.status = OutboxStatus.ABANDONED.value
        msg.retry_count = 5
        msg.last_processed_at = datetime.now(UTC) - timedelta(days=60)
        repo.add(msg)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestOutboxPollPathQueryCounts:
    """The query-shape primitives take the engine from the active domain, so the tests pass none."""

    def _selects(self, statements: list[str]) -> list[str]:
        return [s for s in statements if s.lstrip().upper().startswith("SELECT")]

    def test_find_unprocessed_issues_a_single_select_without_overfetch(
        self, test_domain, sample_metadata
    ):
        _seed(test_domain, sample_metadata)
        repo = test_domain.repository_for(Outbox)

        with assert_no_overfetch(expected_returned=5):
            with assert_query_count(1) as statements:
                ready = repo.find_unprocessed(limit=5)

        assert len(ready) == 5
        # The primitives capture no statements on the in-memory adapter.
        if statements:
            # The database applies the lock and retry-window filters.
            where = self._selects(statements)[0].upper()
            assert "LOCKED_UNTIL" in where
            assert "NEXT_RETRY_AT" in where

    def test_count_by_status_issues_flat_counts_without_wrapper(
        self, test_domain, sample_metadata
    ):
        _seed(test_domain, sample_metadata)
        repo = test_domain.repository_for(Outbox)

        with assert_no_subquery_wrap():
            with assert_query_count(len(OutboxStatus)) as statements:
                counts = repo.count_by_status()

        assert counts[OutboxStatus.PENDING.value] == 5
        assert counts[OutboxStatus.FAILED.value] == 3
        assert counts[OutboxStatus.PUBLISHED.value] == 4
        assert counts[OutboxStatus.ABANDONED.value] == 2
        if statements:
            for stmt in self._selects(statements):
                assert "COUNT(" in stmt.upper()

    def test_cleanup_old_published_issues_single_delete(
        self, test_domain, sample_metadata
    ):
        _seed(test_domain, sample_metadata)
        repo = test_domain.repository_for(Outbox)

        with assert_query_count(1) as statements:
            deleted = repo.cleanup_old_published(older_than_hours=1)

        assert deleted == 4
        if statements:
            assert self._selects(statements) == []

    def test_cleanup_old_abandoned_issues_single_delete(
        self, test_domain, sample_metadata
    ):
        _seed(test_domain, sample_metadata)
        repo = test_domain.repository_for(Outbox)

        with assert_query_count(1) as statements:
            deleted = repo.cleanup_old_abandoned(older_than_hours=1)

        assert deleted == 2
        if statements:
            assert self._selects(statements) == []

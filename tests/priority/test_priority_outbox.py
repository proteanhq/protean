import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.fields import Integer, String
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox, OutboxStatus


class DummyAggregate(BaseAggregate):
    name: String(max_length=50, required=True)
    count: Integer(default=0)


class DummyEvent(BaseEvent):
    aggregate_id: String(required=True)
    name: String(required=True)
    count: Integer(required=True)


def _make_metadata(msg_id, stream_category="test-stream"):
    headers = MessageHeaders(id=msg_id, type="DummyEvent", stream="test-stream")
    domain_meta = DomainMeta(stream_category=stream_category)
    return Metadata(headers=headers, domain=domain_meta)


def _create_outbox_message(msg_id, priority=0, stream_category="test-stream"):
    return Outbox.create_message(
        message_id=msg_id,
        stream_name="test-stream",
        message_type="DummyEvent",
        data={"name": f"Test {msg_id}", "count": 1},
        metadata=_make_metadata(msg_id, stream_category),
        priority=priority,
        correlation_id=f"corr-{msg_id}",
    )


@pytest.fixture
def outbox_domain(test_domain):
    test_domain.config["enable_outbox"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"

    test_domain.register(DummyAggregate)
    test_domain.register(DummyEvent, part_of=DummyAggregate)
    test_domain.init(traverse=False)

    return test_domain


@pytest.mark.database
class TestOutboxPriorityStorage:
    def test_outbox_create_message_with_priority(self, outbox_domain):
        message = _create_outbox_message("neg-50", priority=-50)

        assert message.priority == -50
        assert message.status == OutboxStatus.PENDING.value
        assert message.message_id == "neg-50"

        outbox_repo = outbox_domain._get_outbox_repo("default")
        outbox_repo.add(message)

        fetched = outbox_repo.get(message.id)
        assert fetched.priority == -50

    def test_outbox_default_priority_is_zero(self, outbox_domain):
        metadata = _make_metadata("default-prio")
        message = Outbox.create_message(
            message_id="default-prio",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"name": "Default"},
            metadata=metadata,
        )

        assert message.priority == 0

        outbox_repo = outbox_domain._get_outbox_repo("default")
        outbox_repo.add(message)

        fetched = outbox_repo.get(message.id)
        assert fetched.priority == 0

    def test_outbox_find_unprocessed_orders_by_priority(self, outbox_domain):
        outbox_repo = outbox_domain._get_outbox_repo("default")

        # The rows go in from lowest to highest priority, the reverse of the expected order.
        low = _create_outbox_message("low", priority=-10)
        mid = _create_outbox_message("mid", priority=0)
        high = _create_outbox_message("high", priority=50)

        outbox_repo.add(low)
        outbox_repo.add(mid)
        outbox_repo.add(high)

        messages = outbox_repo.find_unprocessed()

        assert len(messages) == 3
        assert messages[0].message_id == "high"
        assert messages[1].message_id == "mid"
        assert messages[2].message_id == "low"

    def test_outbox_mixed_priorities_processing_order(self, outbox_domain):
        outbox_repo = outbox_domain._get_outbox_repo("default")

        for i in range(5):
            outbox_repo.add(_create_outbox_message(f"low-{i}", priority=-50))

        for i in range(3):
            outbox_repo.add(_create_outbox_message(f"normal-{i}", priority=0))

        for i in range(2):
            outbox_repo.add(_create_outbox_message(f"high-{i}", priority=50))

        messages = outbox_repo.find_unprocessed()

        assert len(messages) == 10

        high_messages = messages[:2]
        for msg in high_messages:
            assert msg.priority == 50
            assert msg.message_id.startswith("high-")

        normal_messages = messages[2:5]
        for msg in normal_messages:
            assert msg.priority == 0
            assert msg.message_id.startswith("normal-")

        low_messages = messages[5:]
        for msg in low_messages:
            assert msg.priority == -50
            assert msg.message_id.startswith("low-")

    def test_outbox_find_by_priority_filter(self, outbox_domain):
        outbox_repo = outbox_domain._get_outbox_repo("default")

        outbox_repo.add(_create_outbox_message("low", priority=-50))
        outbox_repo.add(_create_outbox_message("normal", priority=0))
        outbox_repo.add(_create_outbox_message("high", priority=50))
        outbox_repo.add(_create_outbox_message("critical", priority=100))

        results = outbox_repo.find_by_priority(min_priority=50)

        assert len(results) == 2
        message_ids = {msg.message_id for msg in results}
        assert message_ids == {"high", "critical"}

        assert results[0].priority >= results[1].priority

    def test_outbox_update_priority(self, outbox_domain):
        outbox_repo = outbox_domain._get_outbox_repo("default")

        message = _create_outbox_message("updatable", priority=0)
        outbox_repo.add(message)

        assert message.priority == 0

        message.update_priority(75)
        outbox_repo.add(message)

        fetched = outbox_repo.get(message.id)
        assert fetched.priority == 75

    def test_outbox_update_priority_ignored_for_published(self, outbox_domain):
        outbox_repo = outbox_domain._get_outbox_repo("default")

        message = _create_outbox_message("published-msg", priority=10)
        message.mark_published()
        outbox_repo.add(message)

        message.update_priority(99)

        assert message.priority == 10

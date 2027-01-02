import json
import logging
import shutil
import sqlite3
from pathlib import Path

import pytest
import redis

from protean import Aggregate, Event
from protean.core.unit_of_work import UnitOfWork
from protean.server import Engine
from protean.utils.eventing import Message
from protean.utils.outbox import OutboxStatus
from tests.docs.support import (
    DOCS_SRC,
    REPO_ROOT,
    domain_from_config,
    load_example,
    run_shell_section,
)
from tests.shared import REDIS_URI

pytestmark = pytest.mark.no_test_domain

STREAM = "myapp::order"


def _outbox_rows(example) -> list[tuple[str, str, str]]:
    with example.domain.domain_context():
        rows = example.domain._get_outbox_repo("default").query.all().items
    return sorted((row.type, row.target_broker, row.status) for row in rows)


def test_a_published_event_gets_one_outbox_row_per_broker():
    example = load_example("guides/server/external-event-dispatch/001/domain.py")

    with example.domain.domain_context():
        example.ship_order("1Z999AA10123456784")
        example.pack_order()

    pending = OutboxStatus.PENDING.value
    assert _outbox_rows(example) == [
        ("MyApp.OrderPacked.v1", "default", pending),
        ("MyApp.OrderShipped.v1", "default", pending),
        ("MyApp.OrderShipped.v1", "partner_events", pending),
    ]


def test_the_engine_publishes_the_stripped_envelope_to_the_external_broker():
    example = load_example("guides/server/external-event-dispatch/001/domain.py")

    with example.domain.domain_context():
        order = example.ship_order("1Z999AA10123456784")
        example.pack_order()

    Engine(example.domain, test_mode=True).run()

    assert {status for _, _, status in _outbox_rows(example)} == {
        OutboxStatus.PUBLISHED.value
    }
    with example.domain.domain_context():
        external = example.domain.brokers["partner_events"].read(STREAM, "probe", 10)
        internal = example.domain.brokers["default"].read(STREAM, "probe", 10)

    # Only the published event leaves the bounded context.
    assert len(external) == 1
    _, message = external[0]
    assert message["data"]["order_id"] == order.order_id
    assert message["data"]["tracking_number"] == "1Z999AA10123456784"
    assert message["metadata"]["headers"]["type"] == "MyApp.OrderShipped.v1"
    for internal_field in ("expected_version", "asynchronous", "priority"):
        assert internal_field not in message["metadata"]["domain"]
    assert "event_store" not in message["metadata"]
    assert message["metadata"]["envelope"] == {"specversion": "1.0"}

    # The internal broker still gets both events, with the full metadata.
    assert sorted(m["metadata"]["headers"]["type"] for _, m in internal) == [
        "MyApp.OrderPacked.v1",
        "MyApp.OrderShipped.v1",
    ]
    assert all("priority" in m["metadata"]["domain"] for _, m in internal)


@pytest.fixture
def documented_message():
    """Return the message the page shows, parsed from its one JSON block."""
    page = REPO_ROOT / "docs/guides/server/external-event-dispatch.md"
    [block] = page.read_text(encoding="utf-8").split("```json\n")[1:]
    return json.loads(block.split("```")[0])


def test_the_documented_message_matches_the_one_the_engine_sends(documented_message):
    example = load_example("guides/server/external-event-dispatch/001/domain.py")
    example.domain.event_enricher(lambda event, aggregate: {"tenant_id": "acme-corp"})
    with example.domain.domain_context():
        order = example.ship_order("1Z999AA10123456784")
    Engine(example.domain, test_mode=True).run()
    with example.domain.domain_context():
        [(_, sent)] = example.domain.brokers["partner_events"].read(STREAM, "probe", 10)

    assert documented_message.keys() == sent.keys()
    assert documented_message["data"].keys() == sent["data"].keys()
    documented, actual = documented_message["metadata"], sent["metadata"]
    assert {part: fields.keys() for part, fields in documented.items()} == {
        part: fields.keys() for part, fields in actual.items()
    }
    documented_order = documented_message["data"]["order_id"]
    for name in ("id", "type", "stream"):
        expected = documented["headers"][name].replace(documented_order, order.order_id)
        assert actual["headers"][name] == expected
    for name in ("kind", "stream_category", "version", "sequence_id"):
        assert actual["domain"][name] == documented["domain"][name]
    assert actual["envelope"] == documented["envelope"]
    assert actual["extensions"] == documented["extensions"]


def test_the_subscriber_accepts_the_documented_message(documented_message):
    consumer = load_example("guides/server/external-event-dispatch/002/domain.py")
    with consumer.fulfillment.domain_context():
        consumer.fulfillment.brokers["default"].publish(STREAM, documented_message)
        shipments = _shipments(consumer)

    assert [(s.order_id, s.tracking_number) for s in shipments] == [
        (documented_message["data"]["order_id"], "1Z999AA10123456784")
    ]


def test_the_subscriber_creates_a_second_shipment_for_a_repeated_message(
    documented_message,
):
    consumer = load_example("guides/server/external-event-dispatch/002/domain.py")
    with consumer.fulfillment.domain_context():
        broker = consumer.fulfillment.brokers["default"]
        broker.publish(STREAM, documented_message)
        broker.publish(STREAM, documented_message)
        shipments = _shipments(consumer)

    assert len(shipments) == 2


def test_published_events_without_external_brokers_log_a_warning(caplog):
    example = load_example("guides/server/external-event-dispatch/001/domain.py")
    example.domain.config["outbox"]["external_brokers"] = []

    with caplog.at_level(logging.WARNING):
        example.domain.init()

    assert (
        "Domain has published events but no external_brokers configured in outbox "
        "settings. Published events will only be dispatched internally."
    ) in caplog.messages


def test_configured_external_brokers_do_not_warn(caplog):
    example = load_example("guides/server/external-event-dispatch/001/domain.py")

    with caplog.at_level(logging.WARNING):
        example.domain.init()

    assert not [m for m in caplog.messages if "no external_brokers" in m]


def _shipments(consumer):
    return consumer.fulfillment.repository_for(consumer.Shipment)._dao.query.all().items


def test_the_subscriber_creates_a_shipment_from_the_external_message():
    producer = load_example("guides/server/external-event-dispatch/001/domain.py")
    with producer.domain.domain_context():
        order = producer.ship_order("TRK-1")
        rows = producer.domain._get_outbox_repo("default").find_unprocessed()
    [row] = [r for r in rows if r.target_broker == "partner_events"]
    envelope = Message(data=row.data, metadata=row.metadata_).to_external_dict()
    assert row.metadata_.domain.stream_category == STREAM

    consumer = load_example("guides/server/external-event-dispatch/002/domain.py")
    with consumer.fulfillment.domain_context():
        consumer.fulfillment.brokers["default"].publish(STREAM, envelope)
        shipments = _shipments(consumer)

    assert [(s.order_id, s.tracking_number) for s in shipments] == [
        (order.order_id, "TRK-1")
    ]


@pytest.mark.parametrize(
    "event_type", ["MyApp.OrderPacked.v1", "MyApp.OrderShippedLate.v1"]
)
def test_the_subscriber_ignores_other_event_types(event_type):
    consumer = load_example("guides/server/external-event-dispatch/002/domain.py")
    with consumer.fulfillment.domain_context():
        consumer.fulfillment.brokers["default"].publish(
            "myapp::order",
            {
                "data": {"order_id": "o1", "tracking_number": "TRK-1"},
                "metadata": {"headers": {"type": event_type}},
            },
        )
        shipments = _shipments(consumer)

    assert shipments == []


ONE_PARTNER = "guides/server/external-event-dispatch/partner_broker.toml"
TWO_PARTNERS = "guides/server/external-event-dispatch/two_external_brokers.toml"


def _outbox_domain(path, folder):
    """Build a domain from the TOML at ``path`` with inline brokers in place of Redis."""
    domain = domain_from_config(path, folder)
    for broker in domain.config["brokers"].values():
        broker["provider"] = "inline"

    class Order(Aggregate):
        status: str = "PLACED"

        def ship(self):
            self.status = "SHIPPED"
            self.raise_(OrderShipped(order_id=self.id))

    domain.register(Order)

    class OrderShipped(Event, part_of=Order, published=True):
        order_id: str

    domain.register(OrderShipped)

    domain.init(traverse=False)
    return domain, Order


def _shipped_targets(domain, order_cls):
    with domain.domain_context():
        order = order_cls()
        order.ship()
        with UnitOfWork():
            domain.repository_for(order_cls).add(order)
        rows = domain._get_outbox_repo("default").find_unprocessed()
    return sorted(row.target_broker for row in rows)


def _processors(domain, *, external):
    with domain.domain_context():
        engine = Engine(domain, test_mode=True)
    return {
        processor.broker_provider_name: processor
        for processor in engine._outbox_processors.values()
        if processor.is_external is external
    }


@pytest.mark.parametrize(
    "path, targets",
    [
        (ONE_PARTNER, ["default", "partner_events"]),
        (TWO_PARTNERS, ["analytics_broker", "default", "fulfillment_broker"]),
    ],
    ids=["one-partner", "two-partners"],
)
def test_a_published_event_targets_every_configured_broker(tmp_path, path, targets):
    domain, order_cls = _outbox_domain(path, tmp_path)

    assert domain.config["server"]["default_subscription_type"] == "stream"
    assert domain.has_outbox
    assert _shipped_targets(domain, order_cls) == targets


def test_the_outbox_settings_reach_the_external_processor(tmp_path):
    domain, _ = _outbox_domain(ONE_PARTNER, tmp_path)

    assert sorted(_processors(domain, external=False)) == ["default"]
    [(broker, processor)] = _processors(domain, external=True).items()
    assert broker == "partner_events"
    assert processor.messages_per_tick == 50
    assert processor.tick_interval == 1


def test_two_external_brokers_get_one_processor_each(tmp_path):
    domain, _ = _outbox_domain(TWO_PARTNERS, tmp_path)

    assert sorted(_processors(domain, external=False)) == ["default"]
    assert sorted(_processors(domain, external=True)) == [
        "analytics_broker",
        "fulfillment_broker",
    ]


COMMANDS = "guides/server/external-event-dispatch/commands.sh"
PROJECT_CHECKS = Path(__file__).parent / "project_checks"


@pytest.fixture
def project(tmp_path):
    """Write a ``my_domain`` module that stores its outbox in a SQLite file."""
    shutil.copy(PROJECT_CHECKS / "my_domain.py", tmp_path)
    (tmp_path / "domain.toml").write_text(
        "[databases.default]\n"
        'provider = "sqlite"\n'
        f'database_uri = "sqlite:///{tmp_path / "app.db"}"\n'
        "[server]\n"
        'default_subscription_type = "stream"\n'
        "[brokers.default]\n"
        'provider = "inline"\n'
        "[brokers.partner_events]\n"
        'provider = "inline"\n'
        "[outbox]\n"
        "enabled = true\n"
        'external_brokers = ["partner_events"]\n',
        encoding="utf-8",
    )
    return tmp_path


def test_the_setup_command_creates_the_outbox_table(project):
    result = run_shell_section(COMMANDS, "setup", project)

    assert result.returncode == 0, result.stdout + result.stderr
    with sqlite3.connect(project / "app.db") as connection:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(outbox)")]
    assert "target_broker" in columns


def test_the_server_command_logs_one_processor_per_broker(project):
    assert run_shell_section(COMMANDS, "setup", project).returncode == 0

    result = run_shell_section(COMMANDS, "server", project, "--test-mode")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "outbox-processor-default-to-default" in output
    assert "outbox-processor-default-to-partner_events-external" in output


CONSUMER = "guides/server/external-event-dispatch/consumer_broker.toml"


def _write_consumer_project(folder, config):
    """Write the Fulfillment domain and its ``domain.toml`` to ``folder``."""
    example = DOCS_SRC / "guides/server/external-event-dispatch/002/domain.py"
    shutil.copy(example, folder / "fulfillment.py")
    (folder / "domain.toml").write_text(config, encoding="utf-8")


def _broker_uri(path, broker, folder):
    return domain_from_config(path, folder).config["brokers"][broker]["URI"]


def test_the_consumer_reads_from_the_producers_external_broker(tmp_path):
    producer_uri = _broker_uri(ONE_PARTNER, "partner_events", tmp_path)

    assert _broker_uri(CONSUMER, "default", tmp_path) == producer_uri


def test_the_consumer_server_command_starts_the_subscriber(tmp_path, monkeypatch):
    monkeypatch.setenv("PROTEAN_LOG_LEVEL", "INFO")
    config = (DOCS_SRC / CONSUMER).read_text(encoding="utf-8")
    _write_consumer_project(tmp_path, config.replace('"redis"', '"inline"'))

    result = run_shell_section(COMMANDS, "consumer_server", tmp_path, "--test-mode")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "engine.broker_subscription_started" in output
    assert "fulfillment.OrderEventSubscriber" in output


@pytest.fixture
def partner_redis():
    """Return the URI of an empty Redis database, and empty it after the test."""
    uri = f"{REDIS_URI}/4"
    client = redis.Redis.from_url(uri)
    client.flushdb()
    yield uri
    client.flushdb()
    client.close()


@pytest.mark.redis
def test_the_consumer_receives_the_event_the_producer_dispatched(
    tmp_path, partner_redis
):
    producer = load_example("guides/server/external-event-dispatch/001/domain.py")
    producer.domain.config["brokers"]["partner_events"] = {
        "provider": "redis",
        "URI": partner_redis,
    }
    producer.domain.init()
    with producer.domain.domain_context():
        order = producer.ship_order("TRK-1")
    Engine(producer.domain, test_mode=True).run()

    config = (DOCS_SRC / CONSUMER).read_text(encoding="utf-8")
    config = config.replace("redis://partner-redis:6379/0", partner_redis)
    _write_consumer_project(tmp_path, config)
    consumer = load_example("fulfillment.py", root=tmp_path)
    Engine(consumer.fulfillment, test_mode=True).run()

    with consumer.fulfillment.domain_context():
        shipments = _shipments(consumer)
    assert [(s.order_id, s.tracking_number) for s in shipments] == [
        (order.order_id, "TRK-1")
    ]

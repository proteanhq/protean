import re

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.server import Engine
from protean.server.subscription.config_resolver import ConfigResolver
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

DLQ_STREAM = "library::book:dlq"


def _add_books_and_run(example) -> None:
    # The maintenance task sleeps a full check interval before it sees the
    # shutdown, which would hold every engine run open for that long.
    example.domain.config["server"]["dlq"]["enabled"] = False
    example.domain.init()

    with example.domain.domain_context():
        example.add_book(None)
        example.add_book("9780132350884")
    Engine(example.domain, test_mode=True).run()


def test_a_message_that_keeps_failing_lands_on_the_dlq_stream():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")

    _add_books_and_run(example)

    with example.domain.domain_context():
        entries = example.domain.brokers["default"].read(DLQ_STREAM, "probe", 10)

    # Only the book without an ISBN fails. The handler processes the other one.
    assert len(entries) == 1
    _, dlq_message = entries[0]
    assert dlq_message["data"]["isbn"] is None
    assert dlq_message["_dlq_metadata"]["original_stream"] == "library::book"
    assert dlq_message["_dlq_metadata"]["retry_count"] == 3
    assert dlq_message["_dlq_metadata"]["consumer_group"].endswith(".CatalogHandler")


def _protean(example, monkeypatch, *args: str) -> str:
    # A second `init()` would empty the in-memory event store, so the CLI gets
    # the domain that is already running.
    for module in ("dlq", "eventstore"):
        monkeypatch.setattr(
            f"protean.cli.{module}.load_domain", lambda *_, **__: example.domain
        )
    result = CliRunner().invoke(app, list(args), input="y\n")
    assert result.exit_code == 0, result.output
    return result.output


def _fix_the_handler(example, monkeypatch) -> None:
    monkeypatch.setattr(example, "shelf_label", lambda isbn: isbn or "no-isbn")


def test_a_broker_message_is_replayed_after_the_fix(monkeypatch):
    example = load_example("guides/server/dead-letter-queues/001/domain.py")
    _add_books_and_run(example)
    with example.domain.domain_context():
        [entry] = example.domain.brokers["default"].dlq_list([DLQ_STREAM])

    assert '"isbn": null' in _protean(
        example, monkeypatch, "dlq", "inspect", entry.dlq_id
    )

    _fix_the_handler(example, monkeypatch)
    _protean(example, monkeypatch, "dlq", "replay", entry.dlq_id)
    with example.domain.domain_context():
        Engine(example.domain, test_mode=True).run()

    assert "No DLQ messages found" in _protean(example, monkeypatch, "dlq", "list")
    assert "no-isbn" in example.shelf_labels.values()


def test_an_event_store_position_is_replayed_after_the_fix(monkeypatch):
    example = load_example("guides/server/dead-letter-queues/001/domain.py")
    server = example.domain.config["server"]
    server["default_subscription_type"] = "event_store"
    server["event_store_subscription"].update(
        max_retries=1, retry_delay_seconds=0, recovery_interval_seconds=0
    )
    _add_books_and_run(example)

    listing = _protean(example, monkeypatch, "eventstore", "dlq", "list")
    position = re.search(r"│\s*(\d+)\s*│\s*$", listing, re.MULTILINE)
    assert position, listing
    assert '"isbn": null' in _protean(
        example, monkeypatch, "eventstore", "dlq", "inspect", position[1]
    )

    _fix_the_handler(example, monkeypatch)
    _protean(example, monkeypatch, "eventstore", "dlq", "replay", position[1])

    assert "No exhausted positions." in _protean(
        example, monkeypatch, "eventstore", "dlq", "list"
    )
    assert "no-isbn" in example.shelf_labels.values()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "ConfigResolver builds SubscriptionConfig from a field list that leaves "
        "out dlq_retention_hours and dlq_alert_threshold, so the per-handler "
        "DLQ overrides are dropped"
    ),
)
def test_per_handler_dlq_overrides_reach_the_subscription_config():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")
    example.domain.config["server"]["subscriptions"]["CatalogHandler"] = {
        "dlq_retention_hours": 24,
        "dlq_alert_threshold": 5,
    }

    config = ConfigResolver(example.domain).resolve(example.CatalogHandler)

    assert config.dlq_retention_hours == 24
    assert config.dlq_alert_threshold == 5


def test_with_the_dlq_disabled_the_failed_message_is_dropped():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")
    example.domain.config["server"]["stream_subscription"]["enable_dlq"] = False

    _add_books_and_run(example)

    with example.domain.domain_context():
        entries = example.domain.brokers["default"].read(DLQ_STREAM, "probe", 10)
    assert entries == []


def test_the_engine_resolves_alert_callback_to_page_oncall():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")

    engine = Engine(example.domain, test_mode=True)

    assert engine._dlq_maintenance is not None
    assert engine._dlq_maintenance.alert_callback is example.page_oncall
    assert engine._dlq_maintenance.alert_threshold == 50


def test_the_maintenance_task_calls_page_oncall_with_matching_arguments():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")
    maintenance = Engine(example.domain, test_mode=True)._dlq_maintenance

    # A callback whose parameters do not match the keyword names raises
    # TypeError, which the maintenance task logs and does not re-raise.
    maintenance._invoke_callback(DLQ_STREAM, 73, 50)

    assert len(example.sent_alerts) == 1


def test_page_oncall_sends_one_warning_naming_the_stream_and_depth():
    example = load_example("guides/server/dead-letter-queues/001/domain.py")

    example.page_oncall(dlq_stream=DLQ_STREAM, depth=73, threshold=50)

    assert example.sent_alerts == [
        {
            "summary": f"DLQ {DLQ_STREAM} has 73 entries (threshold 50)",
            "severity": "warning",
        }
    ]

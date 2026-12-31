import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import click
import pytest
import rich
import typer
from typer.testing import CliRunner

from protean import Aggregate, Domain, Event, EventHandler, Subscriber
from protean.cli import app
from protean.cli.dlq import _format_time, _require_subscription
from protean.cli.result import EXIT_USAGE
from protean.exceptions import NoDomainException
from protean.port.broker import BrokerCapabilities, DLQEntry
from protean.utils.mixins import handle
from tests.shared import change_working_directory_to

runner = CliRunner()


def _make_dlq_entry(
    dlq_id: str = "abc-123",
    stream: str = "order",
    consumer_group: str = "handler.OrderHandler",
    failure_reason: str = "max_retries_exceeded",
    retry_count: int = 3,
) -> DLQEntry:
    return DLQEntry(
        dlq_id=dlq_id,
        original_id=dlq_id,
        stream=stream,
        consumer_group=consumer_group,
        payload={"type": "OrderPlaced", "data": {"order_id": "123"}},
        failure_reason=failure_reason,
        failed_at="2026-02-23T10:00:00+00:00",
        retry_count=retry_count,
        dlq_stream=f"{stream}:dlq",
    )


def _mock_domain_with_broker(
    dlq_entries: list[DLQEntry] | None = None,
    has_dlq: bool = True,
):
    mock_domain = MagicMock()
    mock_broker = MagicMock()

    mock_broker.capabilities = (
        BrokerCapabilities.RELIABLE_MESSAGING | BrokerCapabilities.DEAD_LETTER_QUEUE
        if has_dlq
        else BrokerCapabilities.RELIABLE_MESSAGING
    )

    mock_broker.dlq_list.side_effect = lambda dlq_streams, limit: [
        entry for entry in dlq_entries or [] if entry.dlq_stream in dlq_streams
    ][:limit]
    mock_broker.dlq_get.return_value = dlq_entries[0] if dlq_entries else None
    mock_broker.dlq_replay.return_value = True
    mock_broker.dlq_replay_all.return_value = len(dlq_entries) if dlq_entries else 0
    mock_broker.dlq_purge.return_value = len(dlq_entries) if dlq_entries else 0

    mock_domain.brokers = {"default": mock_broker}
    mock_domain.config = {"server": {}}
    mock_domain.registry._elements = {}

    return mock_domain


class TestDlqList:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_list_with_entries(self):
        change_working_directory_to("test7")
        entries = [_make_dlq_entry(), _make_dlq_entry(dlq_id="def-456", stream="user")]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default"), ("user:dlq", "default")],
            ),
        ):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 0
            assert "2 DLQ message(s) found" in result.output

    def test_list_empty(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker([])

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 0
            assert "No DLQ messages found" in result.output

    def test_list_no_broker_dlq_support(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker(has_dlq=False)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 1
            assert "Broker 'default' does not support" in result.output

    def test_list_no_domain_found(self):
        change_working_directory_to("test7")

        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Could not find domain"),
        ):
            result = runner.invoke(app, ["dlq", "list", "--domain", "nonexistent.py"])
            assert result.exit_code != 0
            assert "Error loading" in result.output

    def test_list_no_broker_configured(self):
        change_working_directory_to("test7")
        mock_domain = MagicMock()
        mock_domain.brokers = {"default": None}

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 1
            assert "No default broker configured" in result.output

    def test_list_no_subscriptions_returns_empty(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker([])

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch("protean.cli.dlq.collect_dlq_stream_brokers", return_value=[]),
        ):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 0
            assert "No subscriptions found" in result.output

    def test_list_with_invalid_subscription_filter(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker([])

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch("protean.cli.dlq.collect_dlq_stream_brokers", return_value=[]),
        ):
            result = runner.invoke(
                app,
                [
                    "dlq",
                    "list",
                    "--subscription",
                    "nonexistent_sub",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code != 0
            assert "No subscription found" in result.output

    def test_list_with_long_dlq_id_and_consumer_group(self):
        change_working_directory_to("test7")
        entries = [
            _make_dlq_entry(
                dlq_id="a-very-long-dlq-id-that-exceeds-sixteen-chars",
                consumer_group="some.very.long.module.path.to.a.handler.ClassName",
            )
        ]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(app, ["dlq", "list", "--domain", "publishing7.py"])
            assert result.exit_code == 0
            # Rich truncates the long values with either ellipsis form, so only the count
            # line is checked.
            assert "1 DLQ message(s) found" in result.output


class TestDlqInspect:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_inspect_found(self):
        change_working_directory_to("test7")
        entry = _make_dlq_entry()
        mock_domain = _mock_domain_with_broker([entry])
        mock_broker = mock_domain.brokers["default"]
        mock_broker.dlq_get.return_value = entry

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app, ["dlq", "inspect", "abc-123", "--domain", "publishing7.py"]
            )
            assert result.exit_code == 0
            assert "abc-123" in result.output
            assert "order" in result.output
            assert "max_retries_exceeded" in result.output

    def test_inspect_not_found(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker([])
        mock_broker = mock_domain.brokers["default"]
        mock_broker.dlq_get.return_value = None

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                ["dlq", "inspect", "nonexistent", "--domain", "publishing7.py"],
            )
            assert result.exit_code != 0
            assert "not found" in result.output


class TestDlqReplay:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_replay_success(self):
        change_working_directory_to("test7")
        entry = _make_dlq_entry()
        mock_domain = _mock_domain_with_broker([entry])
        mock_broker = mock_domain.brokers["default"]
        mock_broker.dlq_get.return_value = entry
        mock_broker.dlq_replay.return_value = True

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app, ["dlq", "replay", "abc-123", "--domain", "publishing7.py"]
            )
            assert result.exit_code == 0
            assert "Replayed" in result.output

    def test_replay_not_found(self):
        change_working_directory_to("test7")
        mock_domain = _mock_domain_with_broker([])
        mock_broker = mock_domain.brokers["default"]
        mock_broker.dlq_get.return_value = None

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                ["dlq", "replay", "nonexistent", "--domain", "publishing7.py"],
            )
            assert result.exit_code != 0
            assert "not found" in result.output

    def test_replay_failure(self):
        change_working_directory_to("test7")
        entry = _make_dlq_entry()
        mock_domain = _mock_domain_with_broker([entry])
        mock_broker = mock_domain.brokers["default"]
        mock_broker.dlq_get.return_value = entry
        mock_broker.dlq_replay.return_value = False

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app, ["dlq", "replay", "abc-123", "--domain", "publishing7.py"]
            )
            assert result.exit_code == 1
            assert "Failed to replay message 'abc-123'." in result.output


class TestDlqReplayAll:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_replay_all_success(self):
        change_working_directory_to("test7")
        entries = [_make_dlq_entry(), _make_dlq_entry(dlq_id="def-456")]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                [
                    "dlq",
                    "replay-all",
                    "--subscription",
                    "order",
                    "--yes",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Replayed" in result.output


class TestDlqPurge:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_purge_success(self):
        change_working_directory_to("test7")
        entries = [_make_dlq_entry()]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                [
                    "dlq",
                    "purge",
                    "--subscription",
                    "order",
                    "--yes",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Purged" in result.output

    def test_purge_with_confirmation_prompt(self):
        change_working_directory_to("test7")
        entries = [_make_dlq_entry()]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                [
                    "dlq",
                    "purge",
                    "--subscription",
                    "order",
                    "--domain",
                    "publishing7.py",
                ],
                input="y\n",
            )
            assert result.exit_code == 0
            assert "Purged" in result.output

    def test_replay_all_with_confirmation_prompt(self):
        change_working_directory_to("test7")
        entries = [_make_dlq_entry()]
        mock_domain = _mock_domain_with_broker(entries)

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.cli.dlq.collect_dlq_stream_brokers",
                return_value=[("order:dlq", "default")],
            ),
        ):
            result = runner.invoke(
                app,
                [
                    "dlq",
                    "replay-all",
                    "--subscription",
                    "order",
                    "--domain",
                    "publishing7.py",
                ],
                input="y\n",
            )
            assert result.exit_code == 0
            assert "Replayed" in result.output


class TestRequireSubscription:
    # Current Typer stops on a missing required option before it runs the option
    # callback, so only a direct call reaches the ``None`` case on every version.
    def test_a_missing_subscription_is_a_usage_error(self):
        with pytest.raises(typer.BadParameter, match="stream category") as exc_info:
            _require_subscription(None)

        assert exc_info.value.exit_code == EXIT_USAGE

    def test_a_given_subscription_is_returned_unchanged(self):
        assert _require_subscription("dlqcli::order") == "dlqcli::order"


class TestFormatTime:
    def test_format_valid_iso_timestamp(self):
        assert _format_time("2026-02-23T10:00:00+00:00") == "2026-02-23 10:00:00"

    def test_format_none_returns_dash(self):
        assert _format_time(None) == "-"

    def test_format_empty_string_returns_dash(self):
        assert _format_time("") == "-"

    def test_format_invalid_timestamp_returns_raw(self):
        assert _format_time("not-a-timestamp") == "not-a-timestamp"


class Order(Aggregate):
    name: str


class OrderPlaced(Event, part_of=Order):
    name: str


class OrderHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderAuditHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class PartnerFeed(Subscriber, stream="partner-feed", broker="external"):
    def __call__(self, data: dict) -> None:
        pass


class OrderMirror(Subscriber, stream="dlqcli::order", broker="external"):
    """Reads an external stream with the name of the ``Order`` stream category."""

    def __call__(self, data: dict) -> None:
        pass


PARTNER_DLQ = "partner-feed:dlq"


class _BrokerWithoutDLQ:
    """A broker with no DLQ methods, so a call to one raises ``AttributeError``."""

    capabilities = BrokerCapabilities.RELIABLE_MESSAGING


def _fail(
    broker, dlq_stream: str, name: str = "x", minutes_ago: int = 0, **metadata: str
) -> str:
    """Put an entry on ``dlq_stream`` and return its DLQ ID."""
    failed_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    metadata["failed_at"] = failed_at.isoformat()
    return broker.publish(dlq_stream, {"name": name, "_dlq_metadata": metadata})


def _messages(broker, stream: str) -> list[dict]:
    return [message for _, message in broker._adapter._messages.get(stream, [])]


@pytest.mark.no_test_domain
class TestEachDLQStreamIsReachedOnItsBroker:
    @pytest.fixture
    def domain(self):
        domain = Domain(name="DLQCli")
        domain.config["brokers"] = {
            "default": {"provider": "inline"},
            "external": {"provider": "inline"},
        }
        domain.register(Order)
        domain.register(OrderPlaced)
        domain.register(OrderHandler)
        domain.register(PartnerFeed)
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
        domain.close()

    @pytest.fixture
    def default(self, domain):
        return domain.brokers["default"]

    @pytest.fixture
    def external(self, domain):
        return domain.brokers["external"]

    @pytest.fixture
    def order_dlq(self) -> str:
        return f"{Order.meta_.stream_category}:dlq"

    @pytest.fixture
    def dlq(self, domain, monkeypatch):
        """Run a ``protean dlq`` command on the domain."""
        # The inline broker keeps its messages in memory, so the command must use
        # this domain object.
        monkeypatch.setattr("protean.cli.dlq.load_domain", lambda _: domain)

        def run(*args: str, **kwargs):
            return runner.invoke(app, ["dlq", *args], **kwargs)

        return run

    def test_list_shows_an_entry_on_a_named_broker(self, dlq, external):
        _fail(external, PARTNER_DLQ)

        result = dlq("list")

        assert result.exit_code == 0
        assert "partner-feed" in result.output
        assert "1 DLQ message(s) found." in result.output
        assert "Skipped" not in result.output

    def test_list_shows_the_entries_of_both_brokers_newest_first(
        self, dlq, default, external, order_dlq
    ):
        _fail(default, order_dlq, minutes_ago=5)
        _fail(external, PARTNER_DLQ, minutes_ago=1)

        result = dlq("list")

        assert result.exit_code == 0
        assert "2 DLQ message(s) found." in result.output
        assert result.output.index("partner-feed") < result.output.index(
            Order.meta_.stream_category
        )

    def test_the_limit_applies_across_brokers(self, dlq, default, external, order_dlq):
        _fail(default, order_dlq, minutes_ago=5)
        _fail(default, order_dlq, minutes_ago=4)
        _fail(external, PARTNER_DLQ, minutes_ago=1)

        result = dlq("list", "--limit", "1")

        assert "1 DLQ message(s) found." in result.output
        assert "partner-feed" in result.output
        assert Order.meta_.stream_category not in result.output

    def test_list_filters_by_a_subscription_on_a_named_broker(
        self, dlq, default, external, order_dlq
    ):
        _fail(default, order_dlq)
        _fail(external, PARTNER_DLQ)

        result = dlq("list", "--subscription", "partner-feed")

        assert result.exit_code == 0
        assert "partner-feed" in result.output
        assert "1 DLQ message(s) found." in result.output

    def test_list_shows_an_entry_once_when_two_handlers_share_the_stream(
        self, domain, dlq, default, order_dlq
    ):
        domain.register(OrderAuditHandler)
        domain.init(traverse=False)
        _fail(default, order_dlq)

        result = dlq("list", "--subscription", Order.meta_.stream_category)

        assert "1 DLQ message(s) found." in result.output

    def test_list_leaves_out_a_same_named_stream_on_another_broker(self, dlq, default):
        _fail(default, PARTNER_DLQ)

        result = dlq("list")

        assert result.exit_code == 0
        assert "No DLQ messages found." in result.output

    def test_list_shows_every_entry_of_one_stream(self, dlq, external):
        _fail(external, PARTNER_DLQ)
        _fail(external, PARTNER_DLQ)

        assert "2 DLQ message(s) found." in dlq("list").output

    def test_inspect_finds_an_entry_ahead_of_the_other_streams(
        self, dlq, default, order_dlq
    ):
        dlq_id = _fail(default, order_dlq)

        result = dlq("inspect", dlq_id)

        assert result.exit_code == 0
        assert order_dlq in result.output

    def test_replay_sends_a_backfill_entry_to_its_original_stream(
        self, domain, dlq, default
    ):
        domain.config["server"]["priority_lanes"]["enabled"] = True
        category = Order.meta_.stream_category
        dlq_id = _fail(default, f"{category}:backfill:dlq", original_stream=category)

        result = dlq("replay", dlq_id)

        assert result.exit_code == 0
        assert _messages(default, category) == [{"name": "x"}]

    def test_inspect_shows_an_entry_on_a_named_broker(self, dlq, external):
        dlq_id = _fail(external, PARTNER_DLQ, name="from-partner")

        result = dlq("inspect", dlq_id)

        assert result.exit_code == 0
        assert dlq_id in result.output
        assert PARTNER_DLQ in result.output
        assert "from-partner" in result.output

    def test_replay_publishes_on_the_broker_that_holds_the_entry(
        self, dlq, default, external
    ):
        dlq_id = _fail(external, PARTNER_DLQ)

        result = dlq("replay", dlq_id, "--subscription", "partner-feed")

        assert result.exit_code == 0
        assert _messages(external, PARTNER_DLQ) == []
        assert _messages(external, "partner-feed") == [{"name": "x"}]
        assert _messages(default, "partner-feed") == []

    def test_replay_all_publishes_on_the_broker_that_holds_the_entries(
        self, dlq, default, external
    ):
        _fail(external, PARTNER_DLQ, name="one")
        _fail(external, PARTNER_DLQ, name="two")

        result = dlq("replay-all", "--subscription", "partner-feed", "--yes")

        assert result.exit_code == 0
        assert "Replayed 2 message(s) to stream 'partner-feed'." in result.output
        assert "on broker" not in result.output
        assert _messages(external, PARTNER_DLQ) == []
        assert _messages(external, "partner-feed") == [{"name": "one"}, {"name": "two"}]
        assert _messages(default, "partner-feed") == []

    def test_purge_empties_the_stream_on_its_broker_only(self, dlq, default, external):
        _fail(external, PARTNER_DLQ)
        _fail(default, PARTNER_DLQ)

        result = dlq("purge", "--subscription", "partner-feed", "--yes")

        assert result.exit_code == 0
        assert "Purged 1 message(s) from DLQ." in result.output
        assert "on broker" not in result.output
        assert _messages(external, PARTNER_DLQ) == []
        assert len(_messages(default, PARTNER_DLQ)) == 1

    @pytest.fixture(params=["two_brokers", "backfill"])
    def two_sources(self, request, domain, default, external, order_dlq):
        """Return two (broker, DLQ stream) pairs of the ``Order`` category."""
        if request.param == "backfill":
            domain.config["server"]["priority_lanes"]["enabled"] = True
            backfill_dlq = f"{Order.meta_.stream_category}:backfill:dlq"
            return [(default, order_dlq), (default, backfill_dlq)]
        domain.register(OrderMirror)
        domain.init(traverse=False)
        return [(default, order_dlq), (external, order_dlq)]

    def test_purge_empties_every_stream_of_the_category(self, dlq, two_sources):
        for broker, dlq_stream in two_sources:
            _fail(broker, dlq_stream)

        result = dlq("purge", "--subscription", Order.meta_.stream_category, "--yes")

        assert result.exit_code == 0
        assert "Purged 2 message(s) from DLQ." in result.output
        for broker, dlq_stream in two_sources:
            assert broker.dlq_depth(dlq_stream) == 0
            assert (
                f"Purged 1 message(s) from '{dlq_stream}' on broker '{broker.name}'."
                in result.output
            )

    def test_replay_all_replays_every_stream_on_its_own_broker(self, dlq, two_sources):
        category = Order.meta_.stream_category
        expected: dict[str, list[dict]] = {}
        for index, (broker, dlq_stream) in enumerate(two_sources):
            _fail(broker, dlq_stream, name=str(index))
            expected.setdefault(broker.name, []).append({"name": str(index)})

        result = dlq("replay-all", "--subscription", category, "--yes")

        assert result.exit_code == 0
        assert "Replayed 2 message(s) to stream" in result.output
        for broker, dlq_stream in two_sources:
            assert broker.dlq_depth(dlq_stream) == 0
            assert _messages(broker, category) == expected[broker.name]
            assert (
                f"Replayed 1 message(s) from '{dlq_stream}' on broker '{broker.name}'."
                in result.output
            )

    @pytest.mark.parametrize(
        "command, method, verb",
        [
            ("purge", "dlq_purge", "Purged"),
            ("replay-all", "dlq_replay_all", "Replayed"),
        ],
    )
    def test_finished_streams_are_reported_when_a_later_broker_fails(
        self,
        domain,
        dlq,
        default,
        external,
        order_dlq,
        monkeypatch,
        command,
        method,
        verb,
    ):
        domain.register(OrderMirror)
        domain.init(traverse=False)
        _fail(default, order_dlq)

        def unreachable(*args):
            raise ConnectionError("external is down")

        monkeypatch.setattr(external, method, unreachable)

        result = dlq(command, "--subscription", Order.meta_.stream_category, "--yes")

        assert isinstance(result.exception, ConnectionError)
        assert (
            f"{verb} 1 message(s) from '{order_dlq}' on broker 'default'."
            in result.output
        )

    @pytest.mark.parametrize("command", ["purge", "replay-all"])
    def test_the_prompt_names_each_stream_and_broker_before_any_change(
        self, dlq, two_sources, command
    ):
        for broker, dlq_stream in two_sources:
            _fail(broker, dlq_stream)

        result = dlq(
            command, "--subscription", Order.meta_.stream_category, input="n\n"
        )

        assert result.exit_code == 1
        prompt = result.output.index("[y/N]")
        for broker, dlq_stream in two_sources:
            line = f"DLQ stream '{dlq_stream}' on broker '{broker.name}'"
            assert 0 <= result.output.find(line) < prompt
            assert broker.dlq_depth(dlq_stream) == 1

    def test_the_prompt_for_one_stream_names_only_the_subscription(self, dlq):
        result = dlq("purge", "--subscription", "partner-feed", input="n\n")

        assert (
            "Purge all DLQ messages for subscription 'partner-feed'?" in result.output
        )
        assert "DLQ stream" not in result.output

    @pytest.mark.parametrize("stream", ["feed[x]", "feed[/x]"])
    def test_square_brackets_are_printed_as_they_are(
        self, domain, dlq, external, stream
    ):
        class BracketFeed(Subscriber, stream=stream, broker="external"):
            def __call__(self, data: dict) -> None:
                pass

        domain.register(BracketFeed)
        domain.init(traverse=False)
        dlq_id = _fail(external, f"{stream}:dlq", name="note [/b] [red]")

        listed = dlq("list")
        inspected = dlq("inspect", dlq_id)
        replayed = dlq("replay", dlq_id)
        replayed_all = dlq("replay-all", "--subscription", stream, "--yes")
        unknown = dlq("list", "--subscription", f"other{stream}")

        assert stream in listed.output
        assert f"{stream}:dlq" in inspected.output
        assert "note [/b] [red]" in inspected.output
        assert f"to stream '{stream}'." in replayed.output
        assert f"to stream '{stream}'." in replayed_all.output
        assert f"category 'other{stream}'." in unknown.output
        assert [r.exit_code for r in (listed, inspected, replayed, replayed_all)] == [
            0,
            0,
            0,
            0,
        ]

    @pytest.mark.parametrize("limit", ["0", "-1"])
    def test_list_refuses_a_limit_below_one(self, dlq, limit):
        assert dlq("list", "--limit", limit).exit_code == 2

    @pytest.mark.parametrize(
        "args",
        [
            ("list",),
            ("inspect", "some-id"),
            ("replay", "some-id"),
            ("replay-all", "--yes"),
            ("purge", "--yes"),
        ],
        ids=lambda args: args[0],
    )
    def test_an_empty_subscription_aborts_and_changes_no_stream(
        self, dlq, default, external, order_dlq, args
    ):
        _fail(default, order_dlq)
        _fail(external, PARTNER_DLQ)

        result = dlq(*args, "--subscription", "")

        assert result.exit_code == 1
        assert "No subscription found" in result.output
        assert default.dlq_depth(order_dlq) == 1
        assert external.dlq_depth(PARTNER_DLQ) == 1

    def test_a_stream_on_a_broker_without_dlqs_is_skipped_and_named(
        self, domain, dlq, default, order_dlq, monkeypatch
    ):
        # A narrow console shows that the line does not wrap.
        monkeypatch.setattr(rich.get_console(), "_width", 60)
        monkeypatch.setitem(domain.brokers, "external", _BrokerWithoutDLQ())
        _fail(default, order_dlq)

        result = dlq("list")

        assert result.exit_code == 0
        assert "1 DLQ message(s) found." in result.output
        [skipped] = [line for line in result.output.splitlines() if "Skipped" in line]
        assert skipped == (
            "Skipped 'partner-feed:dlq': broker 'external' does not support "
            "dead letter queues."
        )

    @pytest.mark.parametrize("command", ["purge", "replay-all"])
    def test_a_category_on_two_brokers_is_acted_on_where_dlqs_are_supported(
        self, domain, dlq, default, order_dlq, monkeypatch, command
    ):
        domain.register(OrderMirror)
        domain.init(traverse=False)
        monkeypatch.setitem(domain.brokers, "external", _BrokerWithoutDLQ())
        _fail(default, order_dlq)

        result = dlq(command, "--subscription", Order.meta_.stream_category, "--yes")

        assert result.exit_code == 0
        assert f"Skipped '{order_dlq}': broker 'external'" in result.output
        assert default.dlq_depth(order_dlq) == 0

    def test_every_skipped_stream_is_named(
        self, domain, dlq, default, order_dlq, monkeypatch
    ):
        domain.register(OrderMirror)
        domain.init(traverse=False)
        monkeypatch.setitem(domain.brokers, "external", _BrokerWithoutDLQ())

        result = dlq("list")

        assert f"Skipped '{order_dlq}'" in result.output
        assert f"Skipped '{PARTNER_DLQ}'" in result.output

    def test_a_named_broker_is_reached_when_default_has_no_dlqs(
        self, domain, dlq, external, order_dlq, monkeypatch
    ):
        monkeypatch.setitem(domain.brokers, "default", _BrokerWithoutDLQ())
        _fail(external, PARTNER_DLQ)

        result = dlq("list")

        assert result.exit_code == 0
        assert f"Skipped '{order_dlq}': broker 'default'" in result.output
        assert "1 DLQ message(s) found." in result.output

    @pytest.mark.parametrize(
        "args",
        [
            ("list",),
            ("inspect", "some-id"),
            ("replay", "some-id"),
            ("replay-all", "--yes"),
            ("purge", "--yes"),
        ],
        ids=lambda args: args[0],
    )
    def test_a_command_aborts_when_no_selected_stream_has_a_dlq_broker(
        self, domain, dlq, monkeypatch, args
    ):
        monkeypatch.setitem(domain.brokers, "external", _BrokerWithoutDLQ())

        result = dlq(*args, "--subscription", "partner-feed")

        assert result.exit_code == 1
        assert (
            "Error: Broker 'external' does not support dead letter queues."
            in result.output
        )
        assert "Skipped" not in result.output

    @pytest.mark.parametrize("command", ["replay-all", "purge"])
    def test_a_bulk_command_needs_a_subscription(self, domain, dlq, command):
        broker = domain.brokers["default"]
        _fail(broker, "dlqcli::order:dlq")

        result = dlq(command, "--yes")

        # Current Typer reports "Missing option '--subscription'". The lowest
        # supported Typer runs the option callback instead, which reports
        # "Invalid value for '--subscription'". Both name the option.
        assert result.exit_code == EXIT_USAGE
        assert "'--subscription'" in click.unstyle(result.output)
        assert len(_messages(broker, "dlqcli::order:dlq")) == 1

    def test_list_aborts_when_the_only_broker_has_no_dlqs(self, monkeypatch):
        domain = Domain(name="DLQCli")
        domain.register(Order)
        domain.register(OrderPlaced)
        domain.register(OrderHandler)
        domain.init(traverse=False)
        monkeypatch.setattr("protean.cli.dlq.load_domain", lambda _: domain)
        try:
            with monkeypatch.context() as patched:
                patched.setitem(domain.brokers, "default", _BrokerWithoutDLQ())
                result = runner.invoke(app, ["dlq", "list"])
        finally:
            domain.close()

        assert result.exit_code == 1
        assert (
            "Error: Broker 'default' does not support dead letter queues."
            in result.output
        )

    def test_each_broker_without_dlqs_is_named_once_when_the_command_aborts(
        self, domain, dlq, monkeypatch
    ):
        domain.register(OrderMirror)
        domain.init(traverse=False)
        for name in ("default", "external"):
            monkeypatch.setitem(domain.brokers, name, _BrokerWithoutDLQ())

        result = dlq("list")

        assert result.exit_code == 1
        for name in ("default", "external"):
            assert result.output.count(f"Error: Broker '{name}' does not support") == 1

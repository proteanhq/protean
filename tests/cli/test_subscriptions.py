import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.cli import app
from protean.cli.result import EXIT_USAGE
from protean.exceptions import NoDomainException
from protean.fields import auto
from protean.server.subscription_status import SubscriptionStatus
from tests.cli._envelope import assert_envelope
from tests.shared import change_working_directory_to

runner = CliRunner()


def _make_status(
    handler_name: str = "TestHandler",
    subscription_type: str = "stream",
    stream_category: str = "test",
    lag: int | None = 0,
    pending: int = 0,
    dlq_depth: int = 0,
    consumer_count: int = 1,
    status: str = "ok",
    lag_seconds: float | None = None,
    position_stream: str | None = None,
) -> SubscriptionStatus:
    return SubscriptionStatus(
        name=f"sub-{handler_name.lower()}",
        handler_name=handler_name,
        subscription_type=subscription_type,
        stream_category=stream_category,
        lag=lag,
        pending=pending,
        current_position="10",
        head_position="10",
        status=status,
        consumer_count=consumer_count,
        dlq_depth=dlq_depth,
        lag_seconds=lag_seconds,
        position_stream=position_stream,
    )


def _mock_domain_for_cli() -> MagicMock:
    mock_domain = MagicMock()
    mock_domain.name = "test-domain"
    return mock_domain


class TestSubscriptionsStatus:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_shows_table_with_subscriptions(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status("OrderHandler", "event_store", "order"),
            _make_status(
                "PaymentHandler",
                "stream",
                "payment",
                lag=42,
                pending=3,
                dlq_depth=1,
                status="lagging",
            ),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            # Widen the terminal so Rich does not truncate the handler names.
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
                env={"COLUMNS": "200"},
            )

        assert result.exit_code == 0
        assert "OrderHandler" in result.output
        assert "PaymentHandler" in result.output
        assert "2 subscription(s)" in result.output

    def test_shows_empty_message(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=[],
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
            )

        assert result.exit_code == 0
        assert "No subscriptions found" in result.output

    def test_json_output(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status(
                "OrderHandler", "event_store", "order", lag=5, lag_seconds=30.0
            ),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py", "--json"],
            )

        assert result.exit_code == 0
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        subs = env["data"]["subscriptions"]
        assert len(subs) == 1
        assert subs[0]["handler_name"] == "OrderHandler"
        assert subs[0]["lag_seconds"] == 30.0

    def test_json_output_carries_position_stream(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status(
                "OrderHandler",
                "event_store",
                "order",
                position_stream="position-my.OrderHandler-order",
            ),
            _make_status("BrokerHandler", "broker", "ext"),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py", "--json"],
            )

        assert result.exit_code == 0
        env = assert_envelope(result.stdout)
        by_name = {s["handler_name"]: s for s in env["data"]["subscriptions"]}
        assert by_name["OrderHandler"]["position_stream"] == (
            "position-my.OrderHandler-order"
        )
        assert by_name["BrokerHandler"]["position_stream"] is None

    def test_json_output_empty(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=[],
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py", "--json"],
            )

        assert result.exit_code == 0
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        assert env["data"]["subscriptions"] == []

    def test_domain_loading_error(self):
        change_working_directory_to("test7")

        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("not found"),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "nonexistent.py"],
            )

        # The human output path raises typer.Abort and exits 1. The --json path
        # exits 2 with the envelope.
        assert result.exit_code == 1

    def test_json_load_error_is_envelope(self):
        change_working_directory_to("test7")

        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("not found"),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "nonexistent.py", "--json"],
            )

        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "Error loading Protean domain" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_json_init_failure_is_envelope(self):
        """Covers the init branch of ``_helpers.load_domain``."""
        change_working_directory_to("test7")

        mock_domain = MagicMock()
        mock_domain.name = "test-domain"
        mock_domain.init.side_effect = RuntimeError("adapter down")

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py", "--json"],
            )

        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "Error initialising Protean domain" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_non_json_init_failure_is_unchanged(self):
        """``handle_cli_exceptions`` reports the init failure at exit 1, outside the envelope."""
        change_working_directory_to("test7")

        mock_domain = MagicMock()
        mock_domain.name = "test-domain"
        mock_domain.init.side_effect = RuntimeError("adapter down")

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
            )

        assert result.exit_code == 1
        assert '"status": "error"' not in result.stdout

    def test_table_with_unknown_and_zero_counts(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status(
                "UnknownHandler",
                lag=None,
                dlq_depth=0,
                consumer_count=0,
                status="unknown",
            ),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
            )

        assert result.exit_code == 0
        assert "1 subscription(s)" in result.output
        assert "unknown" in result.output

    def test_table_shows_lag_seconds_column(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status(
                "LaggingHandler",
                "event_store",
                "order",
                lag=5,
                lag_seconds=12.34,
                status="lagging",
            ),
            _make_status(
                "NoSecondsHandler",
                "stream",
                "payment",
                lag=2,
                pending=7,
                dlq_depth=4,
                consumer_count=6,
                lag_seconds=None,
                status="lagging",
            ),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            # Widen the terminal so Rich does not truncate the Lag (s) column.
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
                env={"COLUMNS": "200"},
            )

        assert result.exit_code == 0
        assert "Lag (s)" in result.output
        # A known value renders formatted to one decimal, not its raw repr.
        assert "12.3" in result.output
        assert "12.34" not in result.output
        # The None row shows '-', not '0.0'. Every other cell in that row is a
        # non-zero number, so the '-' can only be the Lag (s) column.
        no_seconds_row = next(
            ln for ln in result.output.splitlines() if "NoSecondsHandler" in ln
        )
        assert "-" in no_seconds_row
        assert "0.0" not in no_seconds_row

    def test_summary_counts(self):
        change_working_directory_to("test7")

        statuses = [
            _make_status("A", status="ok"),
            _make_status("B", lag=5, status="lagging"),
            _make_status("C", lag=None, status="unknown"),
        ]
        mock_domain = _mock_domain_for_cli()

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            patch(
                "protean.server.subscription_status.collect_subscription_statuses",
                return_value=statuses,
            ),
        ):
            result = runner.invoke(
                app,
                ["subscriptions", "status", "--domain", "publishing7.py"],
            )

        assert result.exit_code == 0
        assert "3 subscription(s)" in result.output
        assert "1 ok" in result.output
        assert "1 lagging" in result.output
        assert "1 unknown" in result.output


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str


class ReceiptHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def send_receipt(self, event: OrderPlaced) -> None:
        """Receive the event."""


@pytest.mark.no_test_domain
def test_status_reads_the_subscriptions_of_a_real_domain(monkeypatch):
    domain = Domain(
        name="Store",
        config={
            "outbox": {"enabled": True},
            "server": {"default_subscription_type": "stream"},
        },
    )
    for element in (Order, OrderPlaced, ReceiptHandler):
        domain.register(element)
    domain.init(traverse=False)
    monkeypatch.setattr(
        "protean.cli.subscriptions.load_domain", lambda *_, **__: domain
    )
    try:
        with domain.domain_context():
            order = Order(order_id="order-1")
            order.raise_(OrderPlaced(order_id="order-1"))
            domain.repository_for(Order).add(order)
        result = runner.invoke(app, ["subscriptions", "status", "--json"])
    finally:
        domain.close()

    assert result.exit_code == 0, result.output
    rows = {
        row["handler_name"]: (
            row["subscription_type"],
            row["stream_category"],
            row["lag"],
        )
        for row in json.loads(result.stdout)["data"]["subscriptions"]
    }
    assert rows == {
        "ReceiptHandler": ("stream", "store::order", None),
        "OutboxProcessor": ("outbox", "default \u2192 default", 1),
    }

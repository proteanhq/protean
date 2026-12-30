import json
import logging
import os
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    current_domain,
    handle,
)
from protean.cli import app
from protean.cli.events import (
    _data_keys_summary,
    _extract_trace_ids,
    _format_deprecated,
    _format_time,
    _format_upcaster_chain,
    _truncate_id,
)
from protean.cli.result import EXIT_USAGE
from protean.core.aggregate import apply
from protean.exceptions import NoDomainException
from protean.fields import Identifier, field
from tests.cli._envelope import assert_envelope
from tests.shared import change_working_directory_to

DOMAINS = Path(__file__).parent / "domains"

runner = CliRunner()


def _make_raw_event(
    position: int = 0,
    global_position: int = 0,
    event_type: str = "Test.UserRegistered.v1",
    stream_name: str = "test::user-abc123",
    data: dict | None = None,
) -> dict:
    """Create a raw event dict matching the format returned by `_read_raw()`."""
    return {
        "data": data or {"name": "John", "email": "john@example.com"},
        "type": event_type,
        "stream_name": stream_name,
        "position": position,
        "global_position": global_position,
        "id": f"evt-{global_position}",
        "time": "2026-02-22T10:00:00",
    }


def _mock_domain_with_store(
    read_return: list | None = None,
    read_last_return: dict | None = None,
    identifiers_return: list | None = None,
    aggregates: dict | None = None,
) -> MagicMock:
    mock_domain = MagicMock()
    mock_store = MagicMock()
    # The service's private readers forward to the adapter's, so each pair
    # shares one mock and a test can assert on either name.
    mock_domain.event_store = MagicMock(
        _adapter=mock_store,
        _read_raw=mock_store._read_raw,
        _read_stream_fully=mock_store._read_stream_fully,
        _get_category_messages=mock_store.get_category_messages,
        _get_all_messages=mock_store.get_all_messages,
        _get_last_stream_message=mock_store.get_last_stream_message,
        _stream_ids=mock_store.stream_ids,
    )

    mock_store._read_raw.return_value = read_return or []
    mock_store.get_category_messages.return_value = read_return or []
    mock_store.get_all_messages.return_value = read_return or []
    mock_store._read_stream_fully.return_value = read_return or []
    mock_store.get_last_stream_message.return_value = read_last_return
    mock_store.stream_ids.return_value = identifiers_return or []

    if aggregates is not None:
        mock_domain.registry._elements = {"AGGREGATE": aggregates}
    else:
        mock_domain.registry._elements = {"AGGREGATE": {}}

    return mock_domain


def _make_aggregate_record(
    name: str, stream_category: str = "", is_event_sourced: bool = True
) -> MagicMock:
    record = MagicMock()
    record.cls.__name__ = name
    record.cls.meta_.stream_category = stream_category or f"test::{name.lower()}"
    record.cls.meta_.is_event_sourced = is_event_sourced
    return record


class TestEventsRead:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_read_stream_with_events(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event(0, 1),
            _make_raw_event(1, 3, event_type="Test.UserEmailChanged.v1"),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["events", "read", "test::user-abc123", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            # Rich may truncate long type names in the table, so check for
            # the summary line and key data instead of full type strings.
            assert "Showing 2 event(s) from position 0" in result.output
            assert "name, email" in result.output

    def test_read_empty_stream(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store(read_return=[])

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["events", "read", "test::user-abc123", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "No events found in stream 'test::user-abc123'" in result.output

    def test_read_with_from_offset(self):
        change_working_directory_to("test7")

        events = [_make_raw_event(5, 10)]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "read",
                    "test::user-abc123",
                    "--domain",
                    "publishing7.py",
                    "--from",
                    "5",
                ],
            )
            assert result.exit_code == 0
            mock_domain.event_store._read_raw.assert_called_once_with(
                "test::user-abc123", position=5, limit=20
            )

    def test_read_with_limit(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store(read_return=[_make_raw_event()])

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "read",
                    "test::user-abc123",
                    "--domain",
                    "publishing7.py",
                    "--limit",
                    "5",
                ],
            )
            assert result.exit_code == 0
            mock_domain.event_store._read_raw.assert_called_once_with(
                "test::user-abc123", position=0, limit=5
            )

    def test_read_with_data_flag(self):
        change_working_directory_to("test7")

        events = [_make_raw_event(data={"email": "test@example.com"})]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "read",
                    "test::user-abc123",
                    "--domain",
                    "publishing7.py",
                    "--data",
                ],
            )
            assert result.exit_code == 0
            assert "test@example.com" in result.output

    def test_read_invalid_domain(self):
        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Not found"),
        ):
            result = runner.invoke(
                app, ["events", "read", "some-stream", "--domain", "invalid.py"]
            )
            assert result.exit_code != 0
            assert "Error loading Protean domain" in result.output


class TestEventsStats:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_stats_with_aggregates(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        order_record = _make_aggregate_record(
            "Order", "test::order", is_event_sourced=False
        )

        aggregates = {
            "test.User": user_record,
            "test.Order": order_record,
        }

        events_user = [
            _make_raw_event(0, 1, stream_name="test::user-id1"),
            _make_raw_event(1, 2, stream_name="test::user-id1"),
            _make_raw_event(0, 3, stream_name="test::user-id2"),
        ]

        mock_domain = _mock_domain_with_store(aggregates=aggregates)
        store = mock_domain.event_store._adapter

        def side_effect_read(stream, **kwargs):
            if stream == "test::user":
                return events_user
            return []

        store.get_category_messages.side_effect = side_effect_read

        def side_effect_identifiers(stream_category):
            if stream_category == "test::user":
                return ["id1", "id2"]
            return []

        store.stream_ids.side_effect = side_effect_identifiers

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["events", "stats", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "User" in result.output
            assert "Order" in result.output
            assert "Yes" in result.output  # User is event-sourced.
            assert "No" in result.output  # Order is not event-sourced.
            assert "Total:" in result.output

    def test_stats_no_aggregates(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store(aggregates={})

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["events", "stats", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "No aggregates registered in domain" in result.output

    def test_stats_empty_event_store(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}

        mock_domain = _mock_domain_with_store(
            read_return=[],
            identifiers_return=[],
            aggregates=aggregates,
        )

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                ["events", "stats", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "User" in result.output
            assert "Total: 0 event(s) across 0 aggregate instance(s)" in result.output

    def test_stats_invalid_domain(self):
        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Not found"),
        ):
            result = runner.invoke(app, ["events", "stats", "--domain", "invalid.py"])
            assert result.exit_code != 0
            assert "Error loading Protean domain" in result.output


class TestEventsSearch:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_search_by_exact_type(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event(0, 1, event_type="Test.UserRegistered.v1"),
            _make_raw_event(1, 2, event_type="Test.OrderPlaced.v1"),
            _make_raw_event(2, 3, event_type="Test.UserRegistered.v1"),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "Test.UserRegistered.v1",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert (
                "Found 2 event(s) matching type 'Test.UserRegistered.v1'"
                in result.output
            )

    def test_search_by_partial_type(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event(0, 1, event_type="Test.UserRegistered.v1"),
            _make_raw_event(1, 2, event_type="Test.OrderPlaced.v1"),
            _make_raw_event(2, 3, event_type="Test.UserEmailChanged.v1"),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "User",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            # The partial, case-insensitive match finds both User events.
            assert "Found 2 event(s) matching type 'User'" in result.output

    def test_search_with_category_filter(self):
        change_working_directory_to("test7")

        events = [_make_raw_event(0, 1)]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "UserRegistered",
                    "--domain",
                    "publishing7.py",
                    "--category",
                    "test::user",
                ],
            )
            assert result.exit_code == 0
            mock_domain.event_store._read_raw.assert_called_once_with(
                "test::user", limit=1_000_000
            )

    def test_search_no_results(self):
        change_working_directory_to("test7")

        events = [_make_raw_event(0, 1, event_type="Test.OrderPlaced.v1")]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "UserRegistered",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "No events found matching type 'UserRegistered'" in result.output

    def test_search_with_limit(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event(i, i, event_type="Test.UserRegistered.v1")
            for i in range(10)
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "UserRegistered",
                    "--domain",
                    "publishing7.py",
                    "--limit",
                    "3",
                ],
            )
            assert result.exit_code == 0
            assert "Found 10 event(s)" in result.output
            assert "showing first 3" in result.output

    def test_search_invalid_domain(self):
        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Not found"),
        ):
            result = runner.invoke(
                app,
                ["events", "search", "--type", "Foo", "--domain", "invalid.py"],
            )
            assert result.exit_code != 0
            assert "Error loading Protean domain" in result.output


class TestEventsHistory:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_history_with_events(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}
        events = [
            _make_raw_event(0, 1, event_type="Test.UserRegistered.v1"),
            _make_raw_event(1, 3, event_type="Test.UserEmailChanged.v1"),
        ]

        mock_domain = _mock_domain_with_store(
            read_return=events,
            aggregates=aggregates,
        )
        # The snapshot check reads `get_last_stream_message`, and None means no snapshot.
        mock_domain.event_store._adapter.get_last_stream_message.return_value = None

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "UserRegistered" in result.output
            assert "UserEmailChanged" in result.output
            assert "2 event(s), current version: 1" in result.output

    def test_history_no_events(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}

        mock_domain = _mock_domain_with_store(
            read_return=[],
            aggregates=aggregates,
        )

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "nonexistent",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert (
                "No events found for User with identifier 'nonexistent'"
                in result.output
            )

    def test_history_with_snapshot(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}
        events = [
            _make_raw_event(0, 1, event_type="Test.UserRegistered.v1"),
            _make_raw_event(1, 3, event_type="Test.UserEmailChanged.v1"),
        ]
        snapshot = {"data": {"_version": 1, "name": "John"}, "type": "SNAPSHOT"}

        mock_domain = _mock_domain_with_store(
            read_return=events,
            read_last_return=snapshot,
            aggregates=aggregates,
        )

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Snapshot exists at version 1" in result.output

    def test_history_aggregate_not_found(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store(aggregates={})

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "NonExistent",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code != 0
            assert "Aggregate 'NonExistent' not found" in result.output

    def test_history_with_data_flag(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}
        events = [
            _make_raw_event(
                0,
                1,
                data={"email": "john@example.com", "name": "John"},
            )
        ]

        mock_domain = _mock_domain_with_store(
            read_return=events,
            aggregates=aggregates,
        )
        mock_domain.event_store._adapter.get_last_stream_message.return_value = None

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                    "--data",
                ],
            )
            assert result.exit_code == 0
            assert "john@example.com" in result.output

    def test_history_invalid_domain(self):
        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Not found"),
        ):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "invalid.py",
                ],
            )
            assert result.exit_code != 0
            assert "Error loading Protean domain" in result.output


class TestFormatTime:
    def test_none_returns_dash(self):
        assert _format_time(None) == "-"

    def test_datetime_object(self):
        dt = datetime(2026, 2, 22, 10, 30, 0, tzinfo=UTC)
        assert _format_time(dt) == "2026-02-22 10:30:00"

    def test_iso_string(self):
        assert _format_time("2026-02-22T10:30:00") == "2026-02-22 10:30:00"

    def test_invalid_string_returned_as_is(self):
        assert _format_time("not-a-date") == "not-a-date"

    def test_other_type_returns_str(self):
        assert _format_time(12345) == "12345"


class TestDataKeysSummary:
    def test_none_returns_dash(self):
        assert _data_keys_summary(None) == "-"

    def test_empty_dict_returns_dash(self):
        assert _data_keys_summary({}) == "-"

    def test_few_keys(self):
        assert _data_keys_summary({"a": 1, "b": 2}) == "a, b"

    def test_more_than_five_keys(self):
        data = {f"key{i}": i for i in range(8)}
        result = _data_keys_summary(data)
        assert "(+3 more)" in result


class TestEventsStatsExceptions:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_stats_handles_stream_ids_exception(self, caplog):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}

        mock_domain = _mock_domain_with_store(aggregates=aggregates)
        store = mock_domain.event_store._adapter
        store.stream_ids.side_effect = Exception("Connection error")
        store.get_category_messages.return_value = [_make_raw_event(0, 1)]

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            caplog.at_level(logging.WARNING, logger="protean.cli.events"),
        ):
            result = runner.invoke(
                app,
                ["events", "stats", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "User" in result.output

        assert (
            "Cannot count instances in stream test::user: Connection error"
            in caplog.text
        )

    def test_stats_handles_read_exception(self, caplog):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}

        mock_domain = _mock_domain_with_store(aggregates=aggregates)
        store = mock_domain.event_store._adapter
        store.stream_ids.return_value = ["id1"]
        store.get_category_messages.side_effect = Exception("Connection error")

        with (
            patch("protean.cli._helpers.derive_domain", return_value=mock_domain),
            caplog.at_level(logging.WARNING, logger="protean.cli.events"),
        ):
            result = runner.invoke(
                app,
                ["events", "stats", "--domain", "publishing7.py"],
            )
            assert result.exit_code == 0
            assert "User" in result.output

        assert "Cannot read events in stream test::user: Connection error" in (
            caplog.text
        )


class TestEventsSearchData:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_search_with_data_flag(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event(0, 1, data={"email": "test@example.com"}),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "UserRegistered",
                    "--domain",
                    "publishing7.py",
                    "--data",
                ],
            )
            assert result.exit_code == 0
            assert "test@example.com" in result.output


def _make_raw_event_with_trace(
    position: int = 0,
    global_position: int = 0,
    event_type: str = "Test.UserRegistered.v1",
    stream_name: str = "test::user-abc123",
    data: dict | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
) -> dict:
    """Create a raw event dict with trace metadata populated."""
    event = _make_raw_event(
        position=position,
        global_position=global_position,
        event_type=event_type,
        stream_name=stream_name,
        data=data,
    )
    event["metadata"] = {
        "domain": {
            "correlation_id": correlation_id,
            "causation_id": causation_id,
            "kind": "EVENT",
            "fqn": f"tests.{event_type}",
        }
    }
    return event


class TestExtractTraceIds:
    def test_with_valid_metadata(self):
        msg = _make_raw_event_with_trace(
            correlation_id="corr-abc", causation_id="cause-xyz"
        )
        corr, cause = _extract_trace_ids(msg)
        assert corr == "corr-abc"
        assert cause == "cause-xyz"

    def test_with_none_values(self):
        msg = _make_raw_event_with_trace(correlation_id=None, causation_id=None)
        corr, cause = _extract_trace_ids(msg)
        assert corr == ""
        assert cause == ""

    def test_with_no_metadata_key(self):
        msg = _make_raw_event()
        # `_make_raw_event` adds no metadata key.
        corr, cause = _extract_trace_ids(msg)
        assert corr == ""
        assert cause == ""

    def test_with_metadata_not_dict(self):
        msg = _make_raw_event()
        msg["metadata"] = "not-a-dict"
        corr, cause = _extract_trace_ids(msg)
        assert corr == ""
        assert cause == ""

    def test_with_no_domain_in_metadata(self):
        msg = _make_raw_event()
        msg["metadata"] = {"headers": {"id": "test"}}
        corr, cause = _extract_trace_ids(msg)
        assert corr == ""
        assert cause == ""

    def test_with_domain_not_dict(self):
        msg = _make_raw_event()
        msg["metadata"] = {"domain": "not-a-dict"}
        corr, cause = _extract_trace_ids(msg)
        assert corr == ""
        assert cause == ""


class TestTruncateId:
    def test_short_id_not_truncated(self):
        assert _truncate_id("abc") == "abc"

    def test_exact_length_not_truncated(self):
        assert _truncate_id("12345678") == "12345678"

    def test_long_id_truncated(self):
        assert _truncate_id("abcdefghijklmnop") == "abcdefgh..."

    def test_custom_length(self):
        assert _truncate_id("abcdefghij", length=4) == "abcd..."

    def test_empty_string(self):
        assert _truncate_id("") == ""


class TestEventsReadTrace:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_read_with_trace_flag(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0, 1, correlation_id="corr-111", causation_id="cause-222"
            ),
            _make_raw_event_with_trace(
                1,
                3,
                event_type="Test.UserEmailChanged.v1",
                correlation_id="corr-111",
                causation_id="cause-333",
            ),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "read",
                    "test::user-abc123",
                    "--domain",
                    "publishing7.py",
                    "--trace",
                ],
            )
            assert result.exit_code == 0
            # Rich may truncate the column headers, so match a prefix.
            assert "Correlat" in result.output
            assert "Causat" in result.output
            assert "corr-111" in result.output

    def test_read_without_trace_flag_no_trace_columns(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0, 1, correlation_id="corr-111", causation_id="cause-222"
            )
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "read",
                    "test::user-abc123",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Correlation ID" not in result.output
            assert "Causation ID" not in result.output


class TestEventsSearchTrace:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_search_with_trace_flag(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0, 1, correlation_id="search-corr", causation_id="search-cause"
            ),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "search",
                    "--type",
                    "UserRegistered",
                    "--domain",
                    "publishing7.py",
                    "--trace",
                ],
            )
            assert result.exit_code == 0
            # Rich may truncate the column headers, so match a prefix.
            assert "Correlat" in result.output or "Correl" in result.output
            assert "Causat" in result.output or "Causa" in result.output


class AccountRenamed(Event, part_of="Account"):
    id: str
    name: str = field(max_length=50)


class Account(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)

    def rename(self, name):
        self.raise_(AccountRenamed(id=self.id, name=name))

    @apply
    def on_renamed(self, event: AccountRenamed):
        self.id = event.id
        self.name = event.name


@pytest.mark.eventstore
def test_history_reads_the_whole_stream_past_one_read_page(
    test_domain, small_read_page
):
    test_domain.register(Account)
    test_domain.register(AccountRenamed)
    test_domain.init(traverse=False)

    events = 2 * small_read_page + 5
    account = Account(id="acc-1", name="Start")
    for i in range(events):
        account.rename(name=f"Name {i}")
        test_domain.event_store.append(account._events[-1])

    with patch("protean.cli.events.load_domain", return_value=test_domain):
        result = runner.invoke(
            app,
            ["events", "history", "--aggregate", "Account", "--id", "acc-1"],
        )

    assert result.exit_code == 0, result.output
    assert f"{events} event(s), current version: {events - 1}" in result.output


@pytest.mark.eventstore
class TestEventsAgainstARealStore:
    """Drive the real `EventStore` service, where the other classes mock its adapter."""

    @pytest.fixture(autouse=True)
    def account_events(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountRenamed)
        test_domain.init(traverse=False)

        account = Account(id="acc-1", name="Start")
        for i in range(3):
            account.rename(name=f"Name {i}")
            test_domain.event_store.append(account._events[-1])
        # A row in another category, so a read of the wrong scope counts it.
        test_domain.event_store._write_message(
            "other::thing-1", "Other.ThingHappened.v1", {"x": 1}
        )

    def _invoke(self, test_domain, *args):
        with patch("protean.cli.events.load_domain", return_value=test_domain):
            result = runner.invoke(app, ["events", *args])
        assert result.exit_code == 0, result.output
        return result.output.replace("\n", " ")

    def test_read(self, test_domain):
        stream = f"{Account.meta_.stream_category}-acc-1"

        output = self._invoke(test_domain, "read", stream)

        assert "Showing 3 event(s) from position 0" in output

    def test_stats(self, test_domain):
        output = self._invoke(test_domain, "stats")

        assert "Total: 3 event(s) across 1 aggregate instance(s)" in output

    def test_search(self, test_domain):
        output = self._invoke(test_domain, "search", "--type", "AccountRenamed")

        assert "Found 3 event(s) matching type 'AccountRenamed'" in output

    def test_trace_flat(self, test_domain):
        for stream, correlation_id in [
            ("other::thing-2", "corr-1"),
            ("other::thing-3", "corr-1"),
            ("other::thing-4", "corr-2"),
        ]:
            test_domain.event_store._write_message(
                stream,
                "Other.ThingHappened.v1",
                {"x": 1},
                metadata={
                    "headers": {
                        "id": f"{stream}-msg",
                        "type": "Other.ThingHappened.v1",
                    },
                    "domain": {"correlation_id": correlation_id},
                },
            )
        correlation_id = "corr-1"
        expected = 2

        output = self._invoke(test_domain, "trace", correlation_id, "--flat")

        assert f"Found {expected} event(s) for correlation ID" in output


class Invoice(Aggregate):
    number: Identifier(identifier=True)


class InvoiceIssued(Event, part_of=Invoice):
    number: Identifier(required=True)


class IssueInvoice(Command, part_of=Invoice):
    number: Identifier(identifier=True)


class InvoiceCommandHandler(CommandHandler, part_of=Invoice):
    @handle(IssueInvoice)
    def issue(self, command: IssueInvoice) -> None:
        invoice = Invoice(number=command.number)
        invoice.raise_(InvoiceIssued(number=command.number))
        current_domain.repository_for(Invoice).add(invoice)


@pytest.mark.eventstore
def test_the_trace_tree_shows_a_fact_event_beside_the_domain_event(test_domain):
    test_domain.register(Invoice, fact_events=True)
    for element in (InvoiceIssued, IssueInvoice, InvoiceCommandHandler):
        test_domain.register(element)
    test_domain.init(traverse=False)
    test_domain.process(
        IssueInvoice(number="inv-1"), asynchronous=False, correlation_id="corr-1"
    )

    with patch("protean.cli.events.load_domain", return_value=test_domain):
        result = runner.invoke(app, ["events", "trace", "corr-1"])

    assert result.exit_code == 0, result.output
    nodes = re.findall(r"^(\W*)(CMD|EVT) \w+\.(\w+)\.v1", result.output, re.MULTILINE)
    assert [(bool(branch), kind, name) for branch, kind, name in nodes] == [
        (False, "CMD", "IssueInvoice"),
        (True, "EVT", "InvoiceIssued"),
        (True, "EVT", "InvoiceFactEvent"),
    ]
    assert "Causation tree: 3 message(s) for correlation ID 'corr-1'" in result.output


class TestEventsHistoryTrace:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_history_with_trace_flag(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}
        events = [
            _make_raw_event_with_trace(
                0,
                1,
                event_type="Test.UserRegistered.v1",
                correlation_id="hist-corr-123",
                causation_id="hist-cause-456",
            ),
            _make_raw_event_with_trace(
                1,
                3,
                event_type="Test.UserEmailChanged.v1",
                correlation_id="hist-corr-123",
                causation_id="hist-cause-789",
            ),
        ]

        mock_domain = _mock_domain_with_store(
            read_return=events,
            aggregates=aggregates,
        )
        mock_domain.event_store._adapter.get_last_stream_message.return_value = None

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                    "--trace",
                ],
            )
            assert result.exit_code == 0
            # Rich may truncate the column headers, so match a prefix.
            assert "Correlation" in result.output or "Correlat" in result.output
            assert "Causation" in result.output or "Causat" in result.output
            assert "hist-cor" in result.output

    def test_history_without_trace_flag_no_trace_columns(self):
        change_working_directory_to("test7")

        user_record = _make_aggregate_record("User", "test::user")
        aggregates = {"test.User": user_record}
        events = [
            _make_raw_event_with_trace(
                0,
                1,
                event_type="Test.UserRegistered.v1",
                correlation_id="hist-corr-123",
                causation_id="hist-cause-456",
            ),
        ]

        mock_domain = _mock_domain_with_store(
            read_return=events,
            aggregates=aggregates,
        )
        mock_domain.event_store._adapter.get_last_stream_message.return_value = None

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "history",
                    "--aggregate",
                    "User",
                    "--id",
                    "abc123",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Correlation ID" not in result.output
            assert "Causation ID" not in result.output


class TestEventsTraceFlat:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_trace_flat_finds_matching_events(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0,
                1,
                event_type="Test.PlaceOrder.v1",
                stream_name="test::order:command-abc123",
                correlation_id="trace-corr-abc",
                causation_id=None,
            ),
            _make_raw_event_with_trace(
                0,
                2,
                event_type="Test.OrderPlaced.v1",
                stream_name="test::order-abc123",
                correlation_id="trace-corr-abc",
                causation_id="test::order:command-abc123-0",
            ),
            _make_raw_event_with_trace(
                0,
                3,
                event_type="Test.UserRegistered.v1",
                stream_name="test::user-xyz",
                correlation_id="other-corr-id",
                causation_id=None,
            ),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "trace-corr-abc",
                    "--domain",
                    "publishing7.py",
                    "--flat",
                ],
            )
            assert result.exit_code == 0
            assert (
                "Found 2 event(s) for correlation ID 'trace-corr-abc'" in result.output
            )

    def test_trace_flat_no_matching_events(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0, 1, correlation_id="other-corr", causation_id=None
            ),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "nonexistent-corr-id",
                    "--domain",
                    "publishing7.py",
                    "--flat",
                ],
            )
            assert result.exit_code == 0
            assert (
                "No events found for correlation ID 'nonexistent-corr-id'"
                in result.output
            )

    def test_trace_flat_with_data_flag(self):
        change_working_directory_to("test7")

        events = [
            _make_raw_event_with_trace(
                0,
                1,
                correlation_id="trace-data-corr",
                causation_id=None,
                data={"customer": "Alice", "amount": 100.0},
            ),
        ]
        mock_domain = _mock_domain_with_store(read_return=events)

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "trace-data-corr",
                    "--domain",
                    "publishing7.py",
                    "--flat",
                    "--data",
                ],
            )
            assert result.exit_code == 0
            assert "Alice" in result.output
            assert "100.0" in result.output

    def test_trace_flat_with_empty_event_store(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store(read_return=[])

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "any-corr-id",
                    "--domain",
                    "publishing7.py",
                    "--flat",
                ],
            )
            assert result.exit_code == 0
            assert "No events found for correlation ID 'any-corr-id'" in result.output

    def test_trace_invalid_domain(self):
        with patch(
            "protean.cli._helpers.derive_domain",
            side_effect=NoDomainException("Not found"),
        ):
            result = runner.invoke(
                app,
                ["events", "trace", "any-corr-id", "--domain", "invalid.py"],
            )
            assert result.exit_code != 0
            assert "Error loading Protean domain" in result.output


class TestEventsTraceTree:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_trace_tree_shows_causation_tree(self):
        change_working_directory_to("test7")

        from protean.infra.causation import CausationNode

        root_node = CausationNode(
            message_id="test::order:command-abc123-0",
            message_type="Test.PlaceOrder.v1",
            kind="COMMAND",
            stream="test::order:command-abc123",
            time="2026-02-22T10:00:00",
            global_position=1,
            children=[
                CausationNode(
                    message_id="test::order-abc123-0",
                    message_type="Test.OrderPlaced.v1",
                    kind="EVENT",
                    stream="test::order-abc123",
                    time="2026-02-22T10:00:01",
                    global_position=2,
                ),
            ],
        )

        mock_domain = _mock_domain_with_store()
        mock_domain.event_store.build_causation_tree.return_value = root_node

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "test-corr-id",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "CMD" in result.output
            assert "EVT" in result.output
            assert "PlaceOrder" in result.output
            assert "OrderPlaced" in result.output
            assert "Causation tree: 2 message(s)" in result.output

    def test_trace_tree_empty_store(self):
        change_working_directory_to("test7")

        mock_domain = _mock_domain_with_store()
        mock_domain.event_store.build_causation_tree.return_value = None

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "nonexistent-corr",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "No events found for correlation ID" in result.output

    def test_trace_tree_multi_level_chain(self):
        change_working_directory_to("test7")

        from protean.infra.causation import CausationNode

        root_node = CausationNode(
            message_id="cmd-0",
            message_type="Test.PlaceOrder.v1",
            kind="COMMAND",
            stream="test::order:command-abc123",
            time="2026-02-22T10:00:00",
            global_position=1,
            children=[
                CausationNode(
                    message_id="evt-0",
                    message_type="Test.OrderPlaced.v1",
                    kind="EVENT",
                    stream="test::order-abc123",
                    time="2026-02-22T10:00:01",
                    global_position=2,
                    children=[
                        CausationNode(
                            message_id="cmd-1",
                            message_type="Test.ConfirmOrder.v1",
                            kind="COMMAND",
                            stream="test::order:command-abc123",
                            time="2026-02-22T10:00:02",
                            global_position=3,
                            children=[
                                CausationNode(
                                    message_id="evt-1",
                                    message_type="Test.OrderConfirmed.v1",
                                    kind="EVENT",
                                    stream="test::order-abc123",
                                    time="2026-02-22T10:00:03",
                                    global_position=4,
                                ),
                            ],
                        ),
                    ],
                ),
            ],
        )

        mock_domain = _mock_domain_with_store()
        mock_domain.event_store.build_causation_tree.return_value = root_node

        with patch("protean.cli._helpers.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app,
                [
                    "events",
                    "trace",
                    "chain-corr-id",
                    "--domain",
                    "publishing7.py",
                ],
            )
            assert result.exit_code == 0
            assert "Causation tree: 4 message(s)" in result.output
            assert "PlaceOrder" in result.output
            assert "OrderPlaced" in result.output
            assert "ConfirmOrder" in result.output
            assert "OrderConfirmed" in result.output


def _write_catalog_ir(tmp_path: Path) -> Path:
    """Write an IR file that covers versions, deprecation, upcasters and consumers."""
    ir = {
        "clusters": {
            "app.Order": {
                "events": {
                    "app.OrderPlaced": {
                        "__type__": "Shop.OrderPlaced.v3",
                        "__version__": 3,
                        "element_type": "EVENT",
                        "fields": {},
                        "fqn": "app.OrderPlaced",
                        "name": "OrderPlaced",
                        "part_of": "app.Order",
                        "is_fact_event": False,
                    },
                    "app.OrderCreated": {
                        "__type__": "Shop.OrderCreated.v1",
                        "__version__": 1,
                        "element_type": "EVENT",
                        "fields": {},
                        "fqn": "app.OrderCreated",
                        "name": "OrderCreated",
                        "part_of": "app.Order",
                        "is_fact_event": False,
                        "deprecated": {"since": "0.15", "removal": "0.18"},
                        "superseded_by": "OrderPlaced",
                    },
                },
                "event_handlers": {
                    "app.OrderNotifications": {
                        "name": "OrderNotifications",
                        "handlers": {"Shop.OrderPlaced.v3": ["on_placed"]},
                    }
                },
            }
        },
        "upcasters": {
            "OrderPlaced": [
                {"from_version": 1, "to_version": 2},
                {"from_version": 2, "to_version": 3},
            ]
        },
    }
    ir_file = tmp_path / "catalog-ir.json"
    ir_file.write_text(json.dumps(ir), encoding="utf-8")
    return ir_file


class TestEventsCatalog:
    def test_json_output_carries_full_evolution_data(self, tmp_path: Path):
        ir_file = _write_catalog_ir(tmp_path)
        result = runner.invoke(app, ["events", "catalog", f"--ir={ir_file}", "--json"])
        assert result.exit_code == 0
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        data = env["data"]["events"]
        assert len(data) == 2

        placed = next(e for e in data if e["name"] == "OrderPlaced")
        assert placed["version"] == 3
        assert placed["type"] == "Shop.OrderPlaced.v3"
        assert placed["upcasters"] == [
            {"from_version": 1, "to_version": 2},
            {"from_version": 2, "to_version": 3},
        ]
        assert placed["consumers"] == ["OrderNotifications"]

        created = next(e for e in data if e["name"] == "OrderCreated")
        assert created["deprecated"] == {"since": "0.15", "removal": "0.18"}
        assert created["superseded_by"] == "OrderPlaced"
        assert created["consumers"] == []

    def test_table_output_renders_events(self, tmp_path: Path):
        ir_file = _write_catalog_ir(tmp_path)
        # Widen the terminal so Rich does not truncate the cells we assert on.
        result = runner.invoke(
            app, ["events", "catalog", f"--ir={ir_file}"], env={"COLUMNS": "220"}
        )
        assert result.exit_code == 0
        out = result.output
        assert "Event Catalog" in out
        assert "OrderPlaced" in out
        assert "OrderCreated" in out
        assert "OrderNotifications" in out
        assert "v1→v2→v3" in out
        assert "2 event(s)" in out

    def test_catalog_from_live_domain(self, tmp_path: Path):
        # The `--domain` path loads the IR through `load_domain_ir`.
        domain_file = tmp_path / "shopdomain.py"
        shutil.copyfile(DOMAINS / "shop_with_event.py", domain_file)
        result = runner.invoke(
            app, ["events", "catalog", f"--domain={domain_file}", "--json"]
        )
        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        data = env["data"]["events"]
        assert any(e["name"] == "OrderPlaced" for e in data)

    def test_requires_domain_or_ir(self):
        result = runner.invoke(app, ["events", "catalog"])
        assert result.exit_code == EXIT_USAGE
        # Usage errors go to stderr so a --json run keeps stdout to the envelope.
        assert "provide either" in result.stderr

    def test_domain_and_ir_are_mutually_exclusive(self, tmp_path: Path):
        ir_file = _write_catalog_ir(tmp_path)
        result = runner.invoke(
            app,
            ["events", "catalog", f"--ir={ir_file}", "--domain=some.module"],
        )
        assert result.exit_code == EXIT_USAGE
        assert "mutually exclusive" in result.stderr

    def test_json_usage_error_is_envelope(self):
        result = runner.invoke(app, ["events", "catalog", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "provide either" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_json_missing_ir_file_is_envelope(self, tmp_path: Path):
        missing = tmp_path / "nope.json"
        result = runner.invoke(app, ["events", "catalog", f"--ir={missing}", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "file not found" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_json_unloadable_domain_is_envelope(self):
        result = runner.invoke(
            app, ["events", "catalog", "--domain=nonexistent.module", "--json"]
        )
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "Error loading Protean domain" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_json_init_failure_is_envelope(self):
        mock_domain = MagicMock()
        mock_domain.init.side_effect = RuntimeError("adapter down")
        with patch("protean.cli._ir_utils.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app, ["events", "catalog", "--domain=some.module", "--json"]
            )
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "Error initialising Protean domain" in env["data"]["error"]
        assert "[red]" not in result.stdout

    def test_json_to_ir_failure_is_envelope(self):
        mock_domain = MagicMock()
        mock_domain.to_ir.side_effect = RuntimeError("bad ir")
        with patch("protean.cli._ir_utils.derive_domain", return_value=mock_domain):
            result = runner.invoke(
                app, ["events", "catalog", "--domain=some.module", "--json"]
            )
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "Error generating IR" in env["data"]["error"]

    def test_json_invalid_ir_file_is_envelope(self, tmp_path: Path):
        bad = tmp_path / "bad.json"
        bad.write_text("not valid json {{{", encoding="utf-8")
        result = runner.invoke(app, ["events", "catalog", f"--ir={bad}", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "invalid JSON" in env["data"]["error"]

    def test_json_non_object_ir_file_is_envelope(self, tmp_path: Path):
        f = tmp_path / "list.json"
        f.write_text("[]", encoding="utf-8")
        result = runner.invoke(app, ["events", "catalog", f"--ir={f}", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "not a JSON object" in env["data"]["error"]

    def test_json_unreadable_ir_file_is_envelope(self, tmp_path: Path, monkeypatch):
        f = tmp_path / "ir.json"
        f.write_text("{}", encoding="utf-8")

        def boom(self, *args, **kwargs):
            raise OSError("permission denied")

        monkeypatch.setattr("pathlib.Path.read_text", boom)
        result = runner.invoke(app, ["events", "catalog", f"--ir={f}", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = assert_envelope(result.stdout)
        assert env["status"] == "error"
        assert "could not read" in env["data"]["error"]

    def test_non_json_load_error_stays_exit_1_and_not_an_envelope(self):
        result = runner.invoke(
            app, ["events", "catalog", "--domain=nonexistent.module"]
        )
        # Only the ``--json`` path exits 2 on a load failure.
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "Error loading Protean domain" in " ".join(result.stderr.split())

    def test_json_stdout_clean_when_domain_logs(self, tmp_path: Path, monkeypatch):
        marker = "LEAKY_CATALOG_LOG_1394"
        # Unique module stem: derive_domain imports by file stem and caches in
        # sys.modules, so a name shared with another test's throwaway domain
        # (check's is "logging_domain") would shadow it and skip its import.
        dom = tmp_path / "catalog_leak_domain.py"
        shutil.copyfile(DOMAINS / "catalog_logs_on_import.py", dom)

        # Pin the call itself, not just its effect. Logging is process-global, so
        # once an earlier test configures it, the marker reaches stderr through
        # the root handler whether or not catalog routes it. A spy makes the test
        # fail if catalog stops calling route_logs_to_stderr on the --json path.
        import protean.cli.events as events_mod

        real_route = events_mod.route_logs_to_stderr
        calls: list[tuple] = []

        def spy(*args, **kwargs):
            calls.append((args, kwargs))
            return real_route(*args, **kwargs)

        monkeypatch.setattr(events_mod, "route_logs_to_stderr", spy)

        result = runner.invoke(
            app, ["events", "catalog", f"--domain={dom}:domain", "--json"]
        )
        assert result.exit_code == 0, result.stderr
        assert calls, "catalog did not route logs to stderr on the --json path"
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        assert marker not in result.stdout
        # This proves the log fired. Without it, the stdout check passes on a silent domain.
        assert marker in result.stderr

    def test_empty_ir_reports_no_events(self, tmp_path: Path):
        ir_file = tmp_path / "empty-ir.json"
        ir_file.write_text(json.dumps({"clusters": {}}), encoding="utf-8")
        result = runner.invoke(app, ["events", "catalog", f"--ir={ir_file}"])
        assert result.exit_code == 0
        assert "No events found" in result.output

    def test_json_output_empty_catalog(self, tmp_path: Path):
        ir_file = tmp_path / "empty-ir.json"
        ir_file.write_text(json.dumps({"clusters": {}}), encoding="utf-8")
        result = runner.invoke(app, ["events", "catalog", f"--ir={ir_file}", "--json"])
        assert result.exit_code == 0
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        assert env["data"]["events"] == []


class TestCatalogFormatters:
    def test_deprecated_since_and_removal(self):
        assert (
            _format_deprecated({"since": "0.15", "removal": "0.18"})
            == "since 0.15, removal 0.18"
        )

    def test_deprecated_since_only(self):
        assert _format_deprecated({"since": "0.15"}) == "since 0.15"

    def test_deprecated_removal_only(self):
        assert _format_deprecated({"removal": "0.18"}) == "removal 0.18"

    def test_deprecated_dict_without_versions(self):
        assert _format_deprecated({"reason": "legacy"}) == "yes"

    def test_deprecated_non_dict_falls_back_to_str(self):
        assert _format_deprecated(True) == "True"

    def test_deprecated_none_renders_dash(self):
        assert _format_deprecated(None) == "-"

    def test_deprecated_empty_dict_is_deprecated(self):
        # An empty marker still means deprecated.
        assert _format_deprecated({}) == "yes"

    def test_upcaster_chain_empty(self):
        assert _format_upcaster_chain([]) == "-"

    def test_upcaster_chain_renders_arrows(self):
        edges = [
            {"from_version": 1, "to_version": 2},
            {"from_version": 2, "to_version": 3},
        ]
        assert _format_upcaster_chain(edges) == "v1→v2→v3"

    def test_upcaster_chain_unsorted_is_sorted(self):
        edges = [
            {"from_version": 2, "to_version": 3},
            {"from_version": 1, "to_version": 2},
        ]
        assert _format_upcaster_chain(edges) == "v1→v2→v3"

    def test_upcaster_chain_gap_is_shown(self):
        edges = [
            {"from_version": 1, "to_version": 2},
            {"from_version": 3, "to_version": 4},
        ]
        assert _format_upcaster_chain(edges) == "v1→v2→…→v3→v4"

    def test_upcaster_chain_skips_malformed_edges(self):
        assert _format_upcaster_chain([{"to_version": 2}]) == "-"
        assert (
            _format_upcaster_chain([{"from_version": 1, "to_version": 2}, {"bogus": 1}])
            == "v1→v2"
        )

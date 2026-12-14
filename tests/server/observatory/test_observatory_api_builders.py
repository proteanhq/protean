"""The observatory API builds each response body from plain data.

These tests call the response builders with literal stream, group, consumer
and trace entries. They need no Redis server and no test domain.
"""

import json
import logging

import pytest

from protean.server.observatory.api import (
    _WORKER_ACTIVE_THRESHOLD_MS,
    _WORKER_IDLE_THRESHOLD_MS,
    _build_consumer_rows,
    _build_consumers,
    _build_message_counts,
    _build_overview,
    _build_queue_depth,
    _build_stats,
    _build_streams,
    _build_traces,
    _build_workers,
    _parse_worker_key,
    _trace_fetch_count,
    _trace_worker_key,
    _worker_status,
    _worker_throughput,
    _xinfo_count,
    _xinfo_name,
)

pytestmark = pytest.mark.no_test_domain

NOW_MS = 1_700_000_000_000
WINDOW_START_MS = NOW_MS - 300_000


def _trace(stream_id: str | bytes, **trace: object) -> tuple[object, dict]:
    return stream_id, {b"data": json.dumps(trace).encode()}


def _streams_fixture() -> list[dict]:
    return [
        {
            "name": "orders",
            "length": 10,
            "groups": [
                {b"name": b"OrderHandler", b"pending": 2, b"lag": 3},
                "junk",
                {"name": "OrderProjector", "pending": 5, "lag": 1},
            ],
        },
        {
            "name": "payments",
            "length": 7,
            "groups": [{b"name": b"PaymentHandler", b"pending": 4, b"lag": 9}],
        },
    ]


class TestXinfoHelpers:
    def test_name_is_read_from_bytes_or_str_keys(self):
        assert _xinfo_name({b"name": b"Group"}) == "Group"
        assert _xinfo_name({"name": "Group"}) == "Group"

    def test_count_is_zero_when_missing(self):
        assert _xinfo_count({}, "pending") == 0
        assert _xinfo_count({b"pending": b"7"}, "pending") == 7


class TestBuildMessageCounts:
    def test_counts_and_groups_across_streams(self):
        counts, groups = _build_message_counts(_streams_fixture(), with_groups=True)

        assert counts == {
            "total_messages": 17,
            "in_flight": 11,
            "failed": 0,
            "dlq": 0,
        }
        assert groups == {
            "OrderHandler": {"stream": "orders", "pending": 2, "lag": 3},
            "OrderProjector": {"stream": "orders", "pending": 5, "lag": 1},
            "PaymentHandler": {"stream": "payments", "pending": 4, "lag": 9},
        }
        assert list(groups) == ["OrderHandler", "OrderProjector", "PaymentHandler"]

    def test_group_on_two_streams_keeps_the_last_stream_read(self):
        infos = [
            {"name": "orders", "length": 1, "groups": [{"name": "G", "pending": 2}]},
            {"name": "refunds", "length": 1, "groups": [{"name": "G", "pending": 5}]},
        ]

        counts, groups = _build_message_counts(infos, with_groups=True)

        assert counts["in_flight"] == 7
        assert groups == {"G": {"stream": "refunds", "pending": 5, "lag": 0}}

    def test_without_groups_returns_counts_and_no_groups(self):
        counts, groups = _build_message_counts(_streams_fixture(), with_groups=False)

        assert counts == {
            "total_messages": 17,
            "in_flight": 11,
            "failed": 0,
            "dlq": 0,
        }
        assert groups == {}

    def test_no_streams_returns_zero_counts(self):
        counts, groups = _build_message_counts([], with_groups=True)

        assert counts == {"total_messages": 0, "in_flight": 0, "failed": 0, "dlq": 0}
        assert groups == {}

    def test_stream_without_group_data_counts_its_length(self):
        infos = [{"name": "orders", "length": 6, "groups": None}]

        counts, groups = _build_message_counts(infos, with_groups=True)

        assert counts["total_messages"] == 6
        assert counts["in_flight"] == 0
        assert groups == {}

    def test_undecodable_group_name_stops_that_stream_for_streams(self):
        infos = [
            {
                "name": "orders",
                "length": 10,
                "groups": [
                    {"name": "First", "pending": 1, "lag": 0},
                    {"name": b"\xff", "pending": 2, "lag": 0},
                    {"name": "Third", "pending": 4, "lag": 0},
                ],
            },
            {
                "name": "payments",
                "length": 3,
                "groups": [{"name": "Payer", "pending": 8, "lag": 0}],
            },
        ]

        counts, groups = _build_message_counts(infos, with_groups=True)

        assert counts["total_messages"] == 13
        assert counts["in_flight"] == 9
        assert list(groups) == ["First", "Payer"]

    def test_undecodable_group_name_is_counted_for_stats(self):
        infos = [
            {
                "name": "orders",
                "length": 10,
                "groups": [
                    {"name": "First", "pending": 1, "lag": 0},
                    {"name": b"\xff", "pending": 2, "lag": 0},
                    {"name": "Third", "pending": 4, "lag": 0},
                ],
            }
        ]

        counts, _ = _build_message_counts(infos, with_groups=False)

        assert counts["in_flight"] == 7


class TestBuildStreams:
    def test_body_holds_counts_stream_names_and_groups(self):
        names = ["orders", "payments", "empty"]

        body = _build_streams(names, _streams_fixture())

        assert body == {
            "message_counts": {
                "total_messages": 17,
                "in_flight": 11,
                "failed": 0,
                "dlq": 0,
            },
            "streams": {"count": 3, "names": ["orders", "payments", "empty"]},
            "consumer_groups": {
                "OrderHandler": {"stream": "orders", "pending": 2, "lag": 3},
                "OrderProjector": {"stream": "orders", "pending": 5, "lag": 1},
                "PaymentHandler": {"stream": "payments", "pending": 4, "lag": 9},
            },
        }
        assert list(body) == ["message_counts", "streams", "consumer_groups"]


class TestBuildStats:
    def test_body_holds_outbox_counts_and_stream_names(self):
        outbox = {"app": {"status": "ok", "counts": {"pending": 1}}}

        body = _build_stats(outbox, ["orders", "payments"], _streams_fixture())

        assert body == {
            "outbox": {"app": {"status": "ok", "counts": {"pending": 1}}},
            "message_counts": {
                "total_messages": 17,
                "in_flight": 11,
                "failed": 0,
                "dlq": 0,
            },
            "streams": {"count": 2, "names": ["orders", "payments"]},
        }
        assert list(body) == ["outbox", "message_counts", "streams"]


class TestBuildConsumerRows:
    def test_builds_a_row_per_consumer(self):
        entries = [
            (
                "orders",
                "OrderHandler",
                [
                    {b"name": b"c1", b"pending": 3, b"idle": 120},
                    "junk",
                    {"name": "c2", "pending": 0, "idle": 5},
                ],
            ),
            ("payments", "PaymentHandler", [{"name": "c3"}]),
        ]

        assert _build_consumer_rows(entries) == [
            {
                "consumer_name": "c1",
                "group": "OrderHandler",
                "stream": "orders",
                "pending": 3,
                "idle_ms": 120,
            },
            {
                "consumer_name": "c2",
                "group": "OrderHandler",
                "stream": "orders",
                "pending": 0,
                "idle_ms": 5,
            },
            {
                "consumer_name": "c3",
                "group": "PaymentHandler",
                "stream": "payments",
                "pending": 0,
                "idle_ms": 0,
            },
        ]

    def test_consumers_body_holds_the_rows_and_their_count(self):
        body = _build_consumers([("orders", "G1", [{"name": "c1"}, {"name": "c2"}])])

        assert [r["consumer_name"] for r in body["consumers"]] == ["c1", "c2"]
        assert body["count"] == 2
        assert list(body) == ["consumers", "count"]

    def test_consumers_body_without_entries(self):
        assert _build_consumers([]) == {"consumers": [], "count": 0}

    def test_undecodable_consumer_drops_the_rest_of_its_group_only(self):
        entries = [
            (
                "orders",
                "G1",
                [{"name": "ok"}, {"name": b"\xff"}, {"name": "after"}],
            ),
            ("orders", "G2", [{"name": "other"}]),
        ]

        rows = _build_consumer_rows(entries)

        assert [(r["consumer_name"], r["group"]) for r in rows] == [
            ("ok", "G1"),
            ("other", "G2"),
        ]


def _consumer(name: str, group: str, stream: str, pending: int, idle: int) -> dict:
    return {
        "consumer_name": name,
        "group": group,
        "stream": stream,
        "pending": pending,
        "idle_ms": idle,
    }


class TestWorkerHelpers:
    def test_parse_worker_key_with_hyphenated_hostname(self):
        assert _parse_worker_key("Handler-my-host-42-ab12") == ("my-host", "42")

    def test_parse_worker_key_falls_back_for_other_names(self):
        assert _parse_worker_key("plain") == ("plain", "0")
        assert _parse_worker_key("Handler-host-pid-ab12") == (
            "Handler-host-pid-ab12",
            "0",
        )
        assert _parse_worker_key("host-42-ab12") == ("host-42-ab12", "0")

    def test_trace_worker_key(self):
        trace = {"event": "handler.completed", "worker_id": "H-host-7-ff"}
        assert _trace_worker_key(trace) == "host-7"
        assert _trace_worker_key(None) is None
        assert _trace_worker_key({**trace, "event": "handler.failed"}) is None
        assert _trace_worker_key({**trace, "worker_id": ""}) is None
        assert _trace_worker_key({**trace, "worker_id": 7}) is None

    def test_worker_status_thresholds(self):
        assert _worker_status(1, float("inf")) == "active"
        assert _worker_status(0, _WORKER_ACTIVE_THRESHOLD_MS - 1) == "active"
        assert _worker_status(0, _WORKER_ACTIVE_THRESHOLD_MS) == "idle"
        assert _worker_status(0, _WORKER_IDLE_THRESHOLD_MS - 1) == "idle"
        assert _worker_status(0, _WORKER_IDLE_THRESHOLD_MS) == "offline"


class TestWorkerThroughput:
    def test_counts_completed_handlers_per_ten_second_bucket(self):
        worker = "H-host-7-ff"
        entries = [
            _trace(f"{WINDOW_START_MS}-0", event="handler.completed", worker_id=worker),
            _trace(
                f"{WINDOW_START_MS + 9_999}-1".encode(),
                event="handler.completed",
                worker_id=worker,
            ),
            _trace(
                f"{WINDOW_START_MS + 10_000}-0",
                event="handler.completed",
                worker_id=worker,
            ),
            _trace(f"{NOW_MS - 1}-0", event="handler.completed", worker_id=worker),
            # Outside the window, before and at its end.
            _trace(
                f"{WINDOW_START_MS - 1}-0", event="handler.completed", worker_id=worker
            ),
            _trace(f"{NOW_MS}-0", event="handler.completed", worker_id=worker),
            # An unknown worker, another event and an undecodable entry.
            _trace(f"{NOW_MS - 1}-0", event="handler.completed", worker_id="H-x-1-ff"),
            _trace(f"{NOW_MS - 1}-0", event="handler.failed", worker_id=worker),
            (f"{NOW_MS - 1}-0", {b"data": b"{bad"}),
        ]

        throughput = _worker_throughput(["host-7", "idle-1"], entries, NOW_MS)

        assert list(throughput) == ["host-7", "idle-1"]
        expected = [0] * 30
        expected[0] = 2
        expected[1] = 1
        expected[29] = 1
        assert throughput["host-7"] == expected
        assert throughput["idle-1"] == [0] * 30


class TestBuildWorkers:
    def test_groups_consumers_into_workers(self):
        rows = [
            _consumer(
                "Projector-host-a-1-aa",
                "inventory.projections.Level",
                "stock",
                2,
                400_000,
            ),
            _consumer("Handler-host-a-1-bb", "orders.handlers.Place", "orders", 3, 900),
            _consumer("Dispatcher-host-a-1-cc", "protean.Dispatcher", "cmds", 1, 50),
        ]
        entries = [
            _trace(
                f"{NOW_MS - 5}-0",
                event="handler.completed",
                worker_id="Handler-host-a-1-bb",
            )
        ]

        body = _build_workers(rows, entries, NOW_MS)

        assert body["count"] == 1
        assert body["timestamp"] == NOW_MS
        (worker,) = body["workers"]
        counts = [0] * 30
        counts[29] = 1
        assert worker == {
            "worker_id": "host-a-1",
            "hostname": "host-a",
            "pid": 1,
            "subscriptions": rows,
            "subscription_count": 3,
            "total_pending": 6,
            "min_idle_ms": 50,
            "domain": "inventory, orders",
            "streams": ["cmds", "orders", "stock"],
            "throughput": {
                "window_seconds": 300,
                "bucket_seconds": 10,
                "counts": counts,
                "total": 1,
            },
            "status": "active",
        }

    def test_status_comes_from_idle_time_without_throughput(self):
        rows = [
            _consumer("H-busy-1-aa", "app.H", "s", 0, 10),
            _consumer("H-idle-2-aa", "app.H", "s", 0, _WORKER_ACTIVE_THRESHOLD_MS),
            _consumer("H-gone-3-aa", "app.H", "s", 0, _WORKER_IDLE_THRESHOLD_MS),
        ]

        body = _build_workers(rows, [], NOW_MS)

        statuses = {w["hostname"]: w["status"] for w in body["workers"]}
        assert statuses == {"busy": "active", "idle": "idle", "gone": "offline"}
        assert all(w["throughput"]["total"] == 0 for w in body["workers"])

    def test_sorts_by_domain_then_active_first_then_hostname(self):
        idle = _WORKER_ACTIVE_THRESHOLD_MS
        rows = [
            _consumer("H-b-1-aa", "zeta.H", "s", 0, 10),
            _consumer("H-d-2-aa", "alpha.H", "s", 0, idle),
            _consumer("H-c-3-aa", "alpha.H", "s", 0, 10),
            _consumer("H-a-4-aa", "alpha.H", "s", 0, idle),
        ]

        body = _build_workers(rows, [], NOW_MS)

        assert [w["hostname"] for w in body["workers"]] == ["c", "a", "d", "b"]
        assert body["count"] == 4

    def test_no_consumers_returns_an_empty_list(self):
        assert _build_workers([], [], NOW_MS) == {
            "workers": [],
            "count": 0,
            "timestamp": NOW_MS,
        }

    def test_unparsed_consumer_name_becomes_its_own_worker(self):
        body = _build_workers([_consumer("plain", "app.H", "s", 0, 10)], [], NOW_MS)

        assert body["workers"][0]["worker_id"] == "plain-0"
        assert body["workers"][0]["pid"] == 0


class TestBuildQueueDepth:
    def test_fills_outbox_streams_and_totals(self):
        outbox = [
            ("orders", {"status": "ok", "counts": {"pending": 3, "processing": 2}}),
            ("billing", {"status": "error", "error": "Failed to query outbox"}),
            ("shipping", {"status": "ok", "counts": {"published": 9}}),
        ]

        body = _build_queue_depth(outbox, _streams_fixture(), 123.5)

        assert body == {
            "timestamp": 123.5,
            "outbox": {
                "orders": {"pending": 3, "processing": 2},
                "shipping": {"published": 9},
            },
            "streams": {
                "orders": {
                    "length": 10,
                    "consumer_groups": {
                        "OrderHandler": {"pending": 2, "lag": 3},
                        "OrderProjector": {"pending": 5, "lag": 1},
                    },
                },
                "payments": {
                    "length": 7,
                    "consumer_groups": {"PaymentHandler": {"pending": 4, "lag": 9}},
                },
            },
            "totals": {
                "outbox_pending": 5,
                "stream_depth": 12,
                "consumer_pending": 11,
            },
        }
        assert list(body) == ["timestamp", "outbox", "streams", "totals"]

    def test_duplicate_domain_names_add_to_the_outbox_total(self):
        first = {"status": "ok", "counts": {"pending": 1}}
        second = {"status": "ok", "counts": {"pending": 4}}

        body = _build_queue_depth([("app", first), ("app", second)], [], 0.0)

        assert body["outbox"] == {"app": {"pending": 4}}
        assert body["totals"]["outbox_pending"] == 5

    def test_stream_without_group_data_keeps_its_length(self):
        infos = [{"name": "orders", "length": 4, "groups": None}]

        body = _build_queue_depth([], infos, 0.0)

        assert body["streams"] == {"orders": {"length": 4, "consumer_groups": {}}}
        assert body["totals"] == {
            "outbox_pending": 0,
            "stream_depth": 0,
            "consumer_pending": 0,
        }

    def test_undecodable_group_keeps_the_groups_read_before_it(self):
        infos = [
            {
                "name": "orders",
                "length": 4,
                "groups": [
                    {"name": "First", "pending": 1, "lag": 6},
                    {"name": b"\xff", "pending": 2, "lag": 50},
                    {"name": "Third", "pending": 4, "lag": 70},
                ],
            }
        ]

        body = _build_queue_depth([], infos, 0.0)

        assert body["streams"]["orders"]["consumer_groups"] == {
            "First": {"pending": 1, "lag": 6}
        }
        assert body["totals"]["consumer_pending"] == 1
        assert body["totals"]["stream_depth"] == 6


class TestBuildTraces:
    def _entries(self) -> list:
        return [
            _trace(b"5-0", event="handler.completed", domain="a", message_id="m1"),
            (b"4-0", {b"data": b"{bad"}),
            _trace("3-0", event="handler.failed", domain="b", message_id="m2"),
            _trace(b"2-0", event="handler.started", domain="a", message_id="m1"),
            _trace(b"1-0", event="handler.completed", domain="a", message_id="m3"),
        ]

    def _filters(self, **values: str) -> dict:
        filters = {"domain": None, "stream": None, "event": None, "message_id": None}
        filters.update(values)
        return filters

    def test_stops_at_count_without_filters(self):
        body = _build_traces(self._entries(), self._filters(), 2)

        assert body["count"] == 2
        assert [t["_stream_id"] for t in body["traces"]] == ["5-0", "3-0"]
        assert body["traces"][0] == {
            "event": "handler.completed",
            "domain": "a",
            "message_id": "m1",
            "_stream_id": "5-0",
        }

    def test_filters_by_domain_and_event(self):
        body = _build_traces(
            self._entries(), self._filters(domain="a", event="handler.completed"), 10
        )

        assert [t["_stream_id"] for t in body["traces"]] == ["5-0", "1-0"]
        assert body["count"] == 2

    def test_filters_by_stream(self):
        entries = [
            _trace(b"2-0", stream="orders"),
            _trace(b"1-0", stream="payments"),
        ]

        body = _build_traces(entries, self._filters(stream="payments"), 10)

        assert [t["_stream_id"] for t in body["traces"]] == ["1-0"]

    def test_message_id_reads_past_count(self):
        body = _build_traces(self._entries(), self._filters(message_id="m1"), 1)

        assert [t["_stream_id"] for t in body["traces"]] == ["5-0", "2-0"]
        assert body["count"] == 2

    def test_no_entries(self):
        assert _build_traces([], self._filters(), 5) == {"traces": [], "count": 0}

    def test_fetch_count(self):
        assert _trace_fetch_count(10, None, False) == 10
        assert _trace_fetch_count(10, None, True) == 30
        assert _trace_fetch_count(10, "m1", True) == 5000
        assert _trace_fetch_count(2000, None, True) == 5000
        assert _trace_fetch_count(6000, None, False) == 5000


class TestBuildOverview:
    def test_counts_and_buckets_for_the_window(self):
        now_ms = 1_000_000
        entries = [
            _trace(b"995000-0", event="handler.completed", duration_ms=10),
            _trace(b"995001-0", event="handler.completed", duration_ms=5),
            _trace(b"985000-0", event="handler.failed"),
            _trace(b"700000-0", event="message.dlq"),
            _trace(b"985001-0", event="message.handled"),
            _trace(b"985002-0", event="handler.started"),
            _trace(b"985003-0", event=7),
            (b"985004-0", {b"data": b"{bad"}),
            _trace(b"985005-0", event="handler.failed", duration_ms=100),
        ]

        body = _build_overview(entries, "5m", now_ms)

        assert list(body) == [
            "window",
            "counts",
            "error_count",
            "error_rate",
            "avg_latency_ms",
            "total",
            "bucket_ms",
            "buckets",
        ]
        assert body["window"] == "5m"
        assert body["bucket_ms"] == 10_000
        assert body["counts"] == {
            "handler.completed": 2,
            "handler.failed": 2,
            "message.dlq": 1,
            "message.handled": 1,
            "handler.started": 1,
        }
        assert body["total"] == 7
        assert body["error_count"] == 3
        assert body["error_rate"] == 42.86
        assert body["avg_latency_ms"] == 7.5

        times = [b["time_ms"] for b in body["buckets"]]
        assert times == list(range(700_000, 1_000_001, 10_000))
        by_time = {b["time_ms"]: b for b in body["buckets"]}
        assert by_time[990_000] == {
            "time_ms": 990_000,
            "total": 2,
            "success": 2,
            "errors": 0,
        }
        assert by_time[980_000] == {
            "time_ms": 980_000,
            "total": 4,
            "success": 1,
            "errors": 2,
        }
        assert by_time[700_000]["errors"] == 1

    def test_empty_window(self):
        body = _build_overview([], "1h", 7_200_000)

        assert body["counts"] == {}
        assert body["total"] == 0
        assert body["error_count"] == 0
        assert body["error_rate"] == 0.0
        assert body["avg_latency_ms"] == 0.0
        assert body["bucket_ms"] == 120_000
        assert body["buckets"][0] == {
            "time_ms": 3_600_000,
            "total": 0,
            "success": 0,
            "errors": 0,
        }
        assert len(body["buckets"]) == 31

    def test_trace_without_event_counts_as_unknown(self):
        entries = [
            _trace(b"990000-0", event=7),
            _trace(b"990001-0", domain="a"),
            _trace(b"990002-0", event="handler.failed"),
            _trace(b"990003-0", event="message.dlq"),
        ]

        body = _build_overview(entries, "5m", 1_000_000)

        assert body["counts"] == {
            "unknown": 1,
            "handler.failed": 1,
            "message.dlq": 1,
        }
        by_time = {b["time_ms"]: b for b in body["buckets"]}
        assert by_time[990_000]["errors"] == 2
        assert by_time[990_000]["total"] == 3

    def test_single_trace_sets_the_error_rate(self):
        body = _build_overview(
            [_trace(b"990000-0", event="handler.failed")], "5m", 1_000_000
        )

        assert body["error_rate"] == 100.0

    def test_average_latency_is_rounded_to_two_places(self):
        entries = [
            _trace(b"990000-0", event="handler.completed", duration_ms=1),
            _trace(b"990001-0", event="handler.completed", duration_ms=0),
            _trace(b"990002-0", event="handler.completed", duration_ms=0),
        ]

        body = _build_overview(entries, "5m", 1_000_000)

        assert body["avg_latency_ms"] == 0.33


class TestBuilderLogs:
    """The stream and group builders log the stream or group whose entries fail to decode."""

    @pytest.fixture
    def log(self, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.server.observatory.api")
        return caplog

    def _logged(self, log) -> list[tuple[str, object]]:
        return [(r.getMessage(), r.exc_info and r.exc_info[0]) for r in log.records]

    def test_message_counts_log_the_unreadable_stream(self, log):
        infos = [{"name": "orders", "length": 1, "groups": [{"name": b"\xff"}]}]

        _build_message_counts(infos, with_groups=True)

        assert self._logged(log) == [
            ("Could not decode groups of stream orders", UnicodeDecodeError)
        ]

    def test_consumer_rows_log_the_unreadable_group(self, log):
        _build_consumer_rows([("orders", "G1", [{"name": b"\xff"}])])

        assert self._logged(log) == [
            (
                "Could not decode consumers of group G1 on stream orders",
                UnicodeDecodeError,
            )
        ]

    def test_queue_depth_logs_the_unreadable_groups(self, log):
        infos = [{"name": "orders", "length": 1, "groups": [{"name": b"\xff"}]}]

        _build_queue_depth([], infos, 0.0)

        assert self._logged(log) == [
            ("Could not decode groups of stream orders", UnicodeDecodeError)
        ]

    def test_decodable_entries_log_nothing(self, log):
        _build_message_counts(_streams_fixture(), with_groups=True)
        _build_queue_depth([], _streams_fixture(), 0.0)
        _build_consumer_rows([("orders", "G1", [{"name": "c1"}])])

        assert log.records == []

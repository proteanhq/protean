from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
import redis

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.domain import Domain
from protean.fields import Identifier, String
from protean.infra.causation import (
    CausationNode,
    build_tree_from_group,
    load_correlation_group,
)
from protean.server.observatory.routes.timeline import (
    _decorate_tree,
    _load_traces_for_correlation,
    _sum_tree_duration,
    build_correlation_response,
)

pytestmark = pytest.mark.no_test_domain


class UserRegistered(BaseEvent):
    user_id = Identifier(required=True)
    name = String(required=True)


class UserRenamed(BaseEvent):
    user_id = Identifier(required=True)
    name = String(required=True)


class User(BaseAggregate):
    user_id = Identifier(identifier=True)
    name = String(required=True)


def _correlated_domain(tmp_path, config=None):
    """Yield a domain whose event store holds a command, its event and an event caused by that event, in one correlation."""
    domain = Domain(name="EnrichmentTests", root_path=str(tmp_path), config=config)
    domain._initialize()
    domain.register(User)
    domain.register(UserRegistered, part_of=User)
    domain.register(UserRenamed, part_of=User)
    domain.init(traverse=False)

    with domain.domain_context():
        corr_id = "corr-enrich-001"
        user_id = str(uuid.uuid4())
        stream = f"{User.meta_.stream_category}-{user_id}"

        domain.event_store._adapter.write_message(
            stream,
            "Test.RegisterUser.v1",
            {"user_id": user_id, "name": "Alice"},
            metadata={
                "headers": {
                    "id": "msg-root-cmd",
                    "type": "Test.RegisterUser.v1",
                    "stream": stream,
                },
                "domain": {
                    "kind": "COMMAND",
                    "correlation_id": corr_id,
                    "causation_id": None,
                },
            },
        )

        domain.event_store._adapter.write_message(
            stream,
            "Test.UserRegistered.v1",
            {"user_id": user_id, "name": "Alice"},
            metadata={
                "headers": {
                    "id": "msg-evt-registered",
                    "type": "Test.UserRegistered.v1",
                    "stream": stream,
                },
                "domain": {
                    "kind": "EVENT",
                    "correlation_id": corr_id,
                    "causation_id": "msg-root-cmd",
                },
            },
        )

        domain.event_store._adapter.write_message(
            stream,
            "Test.UserRenamed.v1",
            {"user_id": user_id, "name": "Alice Smith"},
            metadata={
                "headers": {
                    "id": "msg-evt-renamed",
                    "type": "Test.UserRenamed.v1",
                    "stream": stream,
                },
                "domain": {
                    "kind": "EVENT",
                    "correlation_id": corr_id,
                    "causation_id": "msg-evt-registered",
                },
            },
        )

        yield domain, corr_id, user_id, stream


@pytest.fixture
def correlated_domain(tmp_path):
    for domain, corr_id, user_id, stream in _correlated_domain(tmp_path):
        try:
            yield domain, corr_id, user_id, stream
        finally:
            domain.close()


# The core test lane has no Redis server. A real Redis broker connects only on first
# use. Each test replaces only its raw Redis client and sets what XRANGE on the trace
# stream returns.
_REDIS_BROKER_CONFIG = {
    "brokers": {"default": {"provider": "redis", "URI": "redis://127.0.0.1:1/0"}}
}


@pytest.fixture
def traced_domain(tmp_path):
    """Yield the correlated domain with a Redis broker whose raw client is a mock."""
    for domain, corr_id, _, _ in _correlated_domain(tmp_path, _REDIS_BROKER_CONFIG):
        redis_conn = MagicMock(spec=redis.Redis)
        domain.brokers.get("default")._adapter.redis_instance = redis_conn
        try:
            yield domain, corr_id, redis_conn
        finally:
            domain.close()


def _make_timed_group(
    base_time: datetime,
) -> list[dict]:
    return [
        {
            "type": "Test.RegisterUser.v1",
            "stream_name": "test::user-1",
            "global_position": 1,
            "time": base_time,
            "metadata": {
                "headers": {"id": "msg-root-cmd"},
                "domain": {
                    "kind": "COMMAND",
                    "correlation_id": "corr-timed",
                    "causation_id": None,
                },
            },
        },
        {
            "type": "Test.UserRegistered.v1",
            "stream_name": "test::user-1",
            "global_position": 2,
            "time": base_time + timedelta(milliseconds=50),
            "metadata": {
                "headers": {"id": "msg-evt-registered"},
                "domain": {
                    "kind": "EVENT",
                    "correlation_id": "corr-timed",
                    "causation_id": "msg-root-cmd",
                },
            },
        },
        {
            "type": "Test.UserRenamed.v1",
            "stream_name": "test::user-1",
            "global_position": 3,
            "time": base_time + timedelta(milliseconds=120),
            "metadata": {
                "headers": {"id": "msg-evt-renamed"},
                "domain": {
                    "kind": "EVENT",
                    "correlation_id": "corr-timed",
                    "causation_id": "msg-evt-registered",
                },
            },
        },
    ]


def _decorated_tree(group, traces=None):
    """Build ``group``'s causation tree and decorate it as the observatory does."""
    tree = build_tree_from_group(group)
    if tree is not None:
        _decorate_tree(tree, traces or {})
    return tree


class TestCausationNodeNewFields:
    def test_defaults_to_none(self):
        node = CausationNode(
            message_id="m1",
            message_type="SomeEvent",
            kind="EVENT",
            stream="test::user-1",
            time=None,
            global_position=1,
        )
        assert node.handler is None
        assert node.duration_ms is None
        assert node.delta_ms is None

    def test_asdict_includes_new_fields(self):
        node = CausationNode(
            message_id="m1",
            message_type="SomeEvent",
            kind="EVENT",
            stream="test::user-1",
            time="2026-04-01T12:00:00+00:00",
            global_position=1,
            handler="UserProjector",
            duration_ms=23.45,
            delta_ms=50.0,
        )
        d = asdict(node)
        assert d["handler"] == "UserProjector"
        assert d["duration_ms"] == 23.45
        assert d["delta_ms"] == 50.0
        assert d["children"] == []

    def test_asdict_with_none_new_fields(self):
        node = CausationNode(
            message_id="m1",
            message_type="SomeEvent",
            kind="EVENT",
            stream="test::user-1",
            time=None,
            global_position=1,
        )
        d = asdict(node)
        assert d["handler"] is None
        assert d["duration_ms"] is None
        assert d["delta_ms"] is None

    def test_nested_tree_serialization(self):
        child = CausationNode(
            message_id="c1",
            message_type="ChildEvent",
            kind="EVENT",
            stream="test::user-1",
            time=None,
            global_position=2,
            handler="ChildHandler",
            duration_ms=10.0,
            delta_ms=5.0,
        )
        root = CausationNode(
            message_id="r1",
            message_type="RootCmd",
            kind="COMMAND",
            stream="test::user-1",
            time=None,
            global_position=1,
            handler=None,
            duration_ms=None,
            delta_ms=None,
            children=[child],
        )
        d = asdict(root)
        assert len(d["children"]) == 1
        assert d["children"][0]["handler"] == "ChildHandler"
        assert d["children"][0]["duration_ms"] == 10.0
        assert d["children"][0]["delta_ms"] == 5.0


class TestTreeBuilderDeltaMs:
    def test_computes_delta_between_parent_and_child(self):
        base_time = datetime(2026, 4, 1, 12, 0, 0, tzinfo=UTC)
        group = _make_timed_group(base_time)

        tree = _decorated_tree(group)
        assert tree is not None

        assert tree.delta_ms is None

        assert len(tree.children) > 0
        child = tree.children[0]
        assert child.delta_ms is not None
        assert abs(child.delta_ms - 50.0) < 0.01

        # The grandchild comes 120 ms after the root and 70 ms after its parent.
        assert len(child.children) > 0
        grandchild = child.children[0]
        assert grandchild.delta_ms is not None
        assert abs(grandchild.delta_ms - 70.0) < 0.01

    def test_delta_ms_with_iso_string_timestamps(self):
        group = [
            {
                "type": "Test.Evt.v1",
                "stream_name": "test::x-1",
                "global_position": 1,
                "time": "2026-04-01T12:00:00+00:00",
                "metadata": {
                    "headers": {"id": "a1"},
                    "domain": {"kind": "EVENT"},
                },
            },
            {
                "type": "Test.Evt.v1",
                "stream_name": "test::x-1",
                "global_position": 2,
                "time": "2026-04-01T12:00:00.100000+00:00",
                "metadata": {
                    "headers": {"id": "a2"},
                    "domain": {"kind": "EVENT", "causation_id": "a1"},
                },
            },
        ]

        tree = _decorated_tree(group)
        assert tree is not None
        assert len(tree.children) > 0
        assert tree.children[0].delta_ms is not None
        assert abs(tree.children[0].delta_ms - 100.0) < 0.01

    def test_delta_ms_none_when_no_timestamps(self):
        group = [
            {
                "type": "Test.Evt.v1",
                "stream_name": "test::x-1",
                "global_position": 1,
                "metadata": {
                    "headers": {"id": "a1"},
                    "domain": {"kind": "EVENT"},
                },
            },
            {
                "type": "Test.Evt.v1",
                "stream_name": "test::x-1",
                "global_position": 2,
                "metadata": {
                    "headers": {"id": "a2"},
                    "domain": {"kind": "EVENT", "causation_id": "a1"},
                },
            },
        ]

        tree = _decorated_tree(group)
        assert tree is not None
        assert tree.delta_ms is None
        assert len(tree.children) > 0
        assert tree.children[0].delta_ms is None


class TestTreeBuilderTraceEnrichment:
    def test_enriches_handler_and_duration(self):
        base_time = datetime(2026, 4, 1, 12, 0, 0, tzinfo=UTC)
        group = _make_timed_group(base_time)

        traces = {
            "msg-root-cmd": {
                "handler": "RegisterUserHandler",
                "duration_ms": 15.5,
            },
            "msg-evt-registered": {
                "handler": "UserProjector",
                "duration_ms": 8.2,
            },
        }

        tree = _decorated_tree(group, traces)
        assert tree is not None

        assert tree.handler == "RegisterUserHandler"
        assert tree.duration_ms == 15.5

        assert len(tree.children) > 0
        child = tree.children[0]
        assert child.handler == "UserProjector"
        assert child.duration_ms == 8.2

        # The traces hold no entry for the grandchild.
        assert len(child.children) > 0
        grandchild = child.children[0]
        assert grandchild.handler is None
        assert grandchild.duration_ms is None

    @pytest.mark.parametrize("decorate", [False, True], ids=["bare", "empty_traces"])
    def test_graceful_fallback_without_trace_data(self, correlated_domain, decorate):
        domain, corr_id, _, _ = correlated_domain
        store = domain.event_store._adapter
        group = load_correlation_group(store, corr_id)

        tree = _decorated_tree(group) if decorate else build_tree_from_group(group)
        assert tree is not None
        assert tree.handler is None
        assert tree.duration_ms is None

        assert len(tree.children) > 0
        assert tree.children[0].handler is None
        assert tree.children[0].duration_ms is None


def _write(domain, stream, message_id, kind, causation_id, correlation_id):
    domain.event_store._adapter.write_message(
        stream,
        f"Test.{message_id}.v1",
        {},
        metadata={
            "headers": {"id": message_id, "type": f"Test.{message_id}.v1"},
            "domain": {
                "kind": kind,
                "correlation_id": correlation_id,
                "causation_id": causation_id,
            },
        },
    )


def _pre_order(node):
    """Return ``(message_id, time)`` of every node, parent before children."""
    if isinstance(node, CausationNode):
        node = asdict(node)
    pairs = [(node["message_id"], node["time"])]
    for child in node["children"]:
        pairs.extend(_pre_order(child))
    return pairs


class TestDomainAndObservatoryTreesMatch:
    def test_same_nodes_in_the_same_order(self, tmp_path):
        domain = Domain(name="TreeMatch", root_path=str(tmp_path))
        domain._initialize()
        domain.init(traverse=False)

        with domain.domain_context():
            cid = "corr-match"
            _write(domain, "test::order:command-1", "cmd", "COMMAND", None, cid)
            _write(domain, "test::order-1", "placed", "EVENT", "cmd", cid)
            _write(domain, "test::stock-1", "reserved", "EVENT", "placed", cid)
            _write(domain, "test::mail-1", "queued", "EVENT", "placed", cid)
            _write(domain, "test::stock-1", "low", "EVENT", "reserved", cid)
            _write(domain, "test::other-1", "unrelated", "EVENT", None, "other")

            tree = domain.event_store.build_causation_tree(cid)
            response = build_correlation_response([domain], cid)

        assert tree is not None
        assert response is not None
        expected_ids = ["cmd", "placed", "reserved", "low", "queued"]
        assert [mid for mid, _ in _pre_order(tree)] == expected_ids
        assert _pre_order(response["tree"]) == _pre_order(tree)
        assert all(time is not None and "T" in time for _, time in _pre_order(tree))


class TestSumTreeDuration:
    def test_sums_all_durations(self):
        child = CausationNode(
            message_id="c1",
            message_type="E",
            kind="EVENT",
            stream="s",
            time=None,
            global_position=2,
            duration_ms=10.0,
        )
        root = CausationNode(
            message_id="r1",
            message_type="C",
            kind="COMMAND",
            stream="s",
            time=None,
            global_position=1,
            duration_ms=5.5,
            children=[child],
        )
        assert _sum_tree_duration(root) == 15.5

    def test_handles_none_durations(self):
        child = CausationNode(
            message_id="c1",
            message_type="E",
            kind="EVENT",
            stream="s",
            time=None,
            global_position=2,
        )
        root = CausationNode(
            message_id="r1",
            message_type="C",
            kind="COMMAND",
            stream="s",
            time=None,
            global_position=1,
            children=[child],
        )
        assert _sum_tree_duration(root) == 0.0


class TestCorrelationResponseTotalDuration:
    def test_includes_total_duration_ms_key(self, correlated_domain):
        domain, corr_id, _, _ = correlated_domain

        result = build_correlation_response([domain], corr_id)
        assert result is not None
        assert "total_duration_ms" in result
        # The domain has no Redis broker, so it has no trace data.
        assert result["total_duration_ms"] is None

    def test_tree_present_in_response(self, correlated_domain):
        domain, corr_id, _, _ = correlated_domain

        result = build_correlation_response([domain], corr_id)
        assert result is not None
        assert result["tree"] is not None
        tree = result["tree"]
        assert "handler" in tree
        assert "duration_ms" in tree
        assert "delta_ms" in tree


class TestDeltaMsEdgeCases:
    def test_invalid_iso_string_produces_none_delta(self):
        group = [
            {
                "type": "Test.Root.v1",
                "stream_name": "test::x-1",
                "global_position": 1,
                "time": "not-a-valid-iso-timestamp",
                "metadata": {
                    "headers": {"id": "r1"},
                    "domain": {"kind": "COMMAND"},
                },
            },
            {
                "type": "Test.Child.v1",
                "stream_name": "test::x-1",
                "global_position": 2,
                "time": "also-not-valid",
                "metadata": {
                    "headers": {"id": "c1"},
                    "domain": {"kind": "EVENT", "causation_id": "r1"},
                },
            },
        ]
        tree = _decorated_tree(group)
        assert tree is not None
        assert tree.delta_ms is None
        assert len(tree.children) > 0
        assert tree.children[0].delta_ms is None

    def test_non_string_non_datetime_time_returns_none(self):
        group = [
            {
                "type": "Test.Root.v1",
                "stream_name": "test::x-1",
                "global_position": 1,
                "time": 12345,
                "metadata": {
                    "headers": {"id": "r1"},
                    "domain": {"kind": "COMMAND"},
                },
            },
            {
                "type": "Test.Child.v1",
                "stream_name": "test::x-1",
                "global_position": 2,
                "time": 67890,
                "metadata": {
                    "headers": {"id": "c1"},
                    "domain": {"kind": "EVENT", "causation_id": "r1"},
                },
            },
        ]
        tree = _decorated_tree(group)
        assert tree is not None
        assert tree.delta_ms is None
        assert len(tree.children) > 0
        assert tree.children[0].delta_ms is None


def _make_redis_stream_entry(trace_dict: dict) -> tuple:
    """Return a ``(stream_id, fields)`` tuple in the shape of a Redis XRANGE entry."""
    return ("1234567890-0", {"data": json.dumps(trace_dict)})


class TestLoadTracesForCorrelation:
    def test_returns_empty_when_no_redis(self, correlated_domain):
        domain, corr_id, _, _ = correlated_domain
        result = _load_traces_for_correlation([domain], corr_id)
        assert result == {}

    def test_loads_handler_completed_traces(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-root-cmd",
                    "handler": "RegisterUserHandler",
                    "duration_ms": 15.5,
                }
            ),
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-evt-registered",
                    "handler": "UserProjector",
                    "duration_ms": 8.2,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert len(result) == 2
        assert result["msg-root-cmd"]["handler"] == "RegisterUserHandler"
        assert result["msg-root-cmd"]["duration_ms"] == 15.5
        assert result["msg-evt-registered"]["handler"] == "UserProjector"
        assert result["msg-evt-registered"]["duration_ms"] == 8.2

    def test_filters_by_correlation_id(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": "H1",
                    "duration_ms": 10.0,
                }
            ),
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": "other-corr-id",
                    "message_id": "msg-2",
                    "handler": "H2",
                    "duration_ms": 20.0,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert len(result) == 1
        assert "msg-1" in result
        assert "msg-2" not in result

    def test_ignores_non_handler_events(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "outbox.published",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": None,
                }
            ),
            _make_redis_stream_entry(
                {
                    "event": "handler.started",
                    "correlation_id": corr_id,
                    "message_id": "msg-2",
                    "handler": "H1",
                }
            ),
            _make_redis_stream_entry(
                {
                    "event": "handler.failed",
                    "correlation_id": corr_id,
                    "message_id": "msg-3",
                    "handler": "H3",
                    "duration_ms": 5.0,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert len(result) == 1
        assert "msg-3" in result
        assert result["msg-3"]["handler"] == "H3"

    @pytest.mark.parametrize(
        ("raw_duration", "expected"), [("23.45", 23.45), (23, 23.0)]
    )
    def test_coerces_duration_to_float(self, traced_domain, raw_duration, expected):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": "H1",
                    "duration_ms": raw_duration,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert result["msg-1"]["duration_ms"] == expected
        assert isinstance(result["msg-1"]["duration_ms"], float)

    def test_invalid_duration_becomes_none(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": "H1",
                    "duration_ms": "not-a-number",
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert result["msg-1"]["duration_ms"] is None

    def test_handles_malformed_json_gracefully(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            ("1234567890-0", {"data": "not-valid-json{{{"}),
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": "H1",
                    "duration_ms": 5.0,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert len(result) == 1

    def test_xrange_failure_returns_empty(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.side_effect = Exception("Redis down")

        result = _load_traces_for_correlation([domain], corr_id)

        assert result == {}

    def test_skips_entries_without_message_id(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "handler": "H1",
                    "duration_ms": 5.0,
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert len(result) == 0

    def test_none_duration_preserved(self, traced_domain):
        domain, corr_id, redis_conn = traced_domain

        redis_conn.xrange.return_value = [
            _make_redis_stream_entry(
                {
                    "event": "handler.completed",
                    "correlation_id": corr_id,
                    "message_id": "msg-1",
                    "handler": "H1",
                }
            ),
        ]

        result = _load_traces_for_correlation([domain], corr_id)

        assert result["msg-1"]["duration_ms"] is None

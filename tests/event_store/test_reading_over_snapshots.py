from unittest.mock import patch

import pytest

import protean.infra.event_store as event_store_module
from protean.utils.eventing import Message

pytestmark = pytest.mark.eventstore


def _metadata(stream_name, message_type, message_id):
    return {
        "domain": {"kind": "EVENT"},
        "headers": {"id": message_id, "type": message_type, "stream": stream_name},
    }


def _write_event(store, stream_name, n):
    store.write_message(
        stream_name,
        "Ticked",
        {"n": n},
        _metadata(stream_name, "Ticked", f"{stream_name}-{n}"),
    )


# A snapshot row has ``type == "SNAPSHOT"`` and no metadata, and deserializing its
# ``None`` metadata raises. ``_load_aggregate_current`` and ``create_snapshot`` write
# these rows. ``read`` and ``read_all`` return only events and commands. ``read_all``
# pages on raw rows, so a snapshot row between events must neither end the read
# early nor make the cursor skip or repeat a row.
def _write_snapshot(store, category, identifier, version=0):
    store.write_message(
        f"{category}:snapshot-{identifier}", "SNAPSHOT", {"_version": version}
    )


def _types(messages):
    return [m.metadata.headers.type for m in messages]


def _ns(messages):
    return [m.data["n"] for m in messages]


def test_read_all_over_store_with_snapshot_yields_events_only(test_domain):
    store = test_domain.event_store._adapter
    for i in range(4):
        _write_event(store, "user-1", i)
    _write_snapshot(store, "user", "1")

    messages = list(test_domain.event_store.read_all("$all"))

    assert len(messages) == 4, "Expected the four events, got a different count"
    assert all(isinstance(m, Message) for m in messages)
    assert "SNAPSHOT" not in _types(messages)
    assert _ns(messages) == [0, 1, 2, 3]


def test_read_all_stream_reads_over_store_with_snapshot_does_not_raise(test_domain):
    """``read("$all")`` skips a snapshot row, whose ``None`` metadata raises ``TypeError`` on deserialize."""
    store = test_domain.event_store._adapter
    for i in range(3):
        _write_event(store, "user-1", i)
    _write_snapshot(store, "user", "1")

    messages = test_domain.event_store.read("$all")

    assert len(messages) == 3
    assert "SNAPSHOT" not in _types(messages)
    assert _ns(messages) == [0, 1, 2]


def test_read_all_snapshot_on_page_boundary_drops_no_events(test_domain):
    """The snapshot is the last raw row of the first page, so paging on filtered messages would read that page as short and stop."""
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    _write_snapshot(store, "user", "1")
    _write_event(store, "user-1", 1)
    _write_event(store, "user-1", 2)
    _write_event(store, "user-1", 3)

    messages = list(test_domain.event_store.read_all("$all", page_size=2))

    assert _ns(messages) == [0, 1, 2, 3], "an event was dropped or duplicated"
    assert "SNAPSHOT" not in _types(messages)


def test_read_all_full_page_of_only_snapshots_still_advances(test_domain):
    """A reader that stopped on the yielded count would stop at the page of two snapshots and lose the event."""
    store = test_domain.event_store._adapter
    _write_snapshot(store, "user", "1")
    _write_snapshot(store, "user", "2")
    _write_event(store, "user-1", 0)

    messages = list(test_domain.event_store.read_all("$all", page_size=2))

    assert _ns(messages) == [0]
    assert "SNAPSHOT" not in _types(messages)


def test_read_all_page_size_one_with_snapshot(test_domain):
    """A page holding only a snapshot row yields nothing, and the read must neither stop nor re-read that row."""
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    _write_snapshot(store, "user", "1")
    _write_event(store, "user-1", 1)

    messages = list(test_domain.event_store.read_all("$all", page_size=1))

    assert _ns(messages) == [0, 1]
    assert "SNAPSHOT" not in _types(messages)


def test_read_last_message_skips_a_trailing_snapshot(test_domain):
    """Outbox reconciliation reads ``$all`` this way, and a trailing snapshot's ``None`` metadata would crash its sweep."""
    store = test_domain.event_store._adapter
    for i in range(3):
        _write_event(store, "user-1", i)
    _write_snapshot(store, "user", "1")

    last = test_domain.event_store.read_last_message("$all")

    assert last is not None
    assert last.metadata.headers.type != "SNAPSHOT"
    assert last.data["n"] == 2


def test_read_last_message_walks_back_over_a_run_of_snapshots(test_domain):
    # One loading batch can snapshot several aggregates one after another, so the tail
    # of ``$all`` can hold more snapshot rows than one scan window.
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    _write_event(store, "user-1", 1)
    _write_snapshot(store, "user", "1")
    _write_snapshot(store, "user", "2")
    _write_snapshot(store, "user", "3")

    # With the window patched to 2, the three trailing snapshots span more than one window.
    with patch.object(event_store_module, "_SNAPSHOT_TAIL_WINDOW", 2):
        last = test_domain.event_store.read_last_message("$all")

    assert last is not None
    assert last.metadata.headers.type != "SNAPSHOT"
    assert last.data["n"] == 1


def test_read_last_message_scan_is_bounded_near_the_tail(test_domain):
    """A capped scan from position 0 would return a stale row on a store larger than the cap."""
    store = test_domain.event_store._adapter
    for i in range(6):
        _write_event(store, "user-1", i)
    _write_snapshot(store, "user", "1")

    with patch.object(event_store_module, "_SNAPSHOT_TAIL_WINDOW", 2):
        service = test_domain.event_store
        with patch.object(service, "_read_raw", wraps=service._read_raw) as spy:
            last = test_domain.event_store.read_last_message("$all")

    assert last is not None
    assert last.data["n"] == 5

    assert spy.call_args_list, "the snapshot tail should have triggered a scan"
    for call in spy.call_args_list:
        assert call.kwargs["position"] > 0
        assert call.kwargs["limit"] == 2


def test_read_last_message_none_when_only_snapshots(test_domain):
    store = test_domain.event_store._adapter
    _write_snapshot(store, "user", "1")
    _write_snapshot(store, "user", "2")

    assert test_domain.event_store.read_last_message("$all") is None


def test_category_read_over_store_with_snapshot_unchanged(test_domain):
    store = test_domain.event_store._adapter
    for i in range(3):
        _write_event(store, "user-1", i)
    _write_snapshot(store, "user", "1")

    paged = list(test_domain.event_store.read_all("user", page_size=2))
    direct = test_domain.event_store.read("user")

    assert _ns(paged) == [0, 1, 2]
    assert _ns(direct) == [0, 1, 2]
    assert "SNAPSHOT" not in _types(paged)
    assert "SNAPSHOT" not in _types(direct)


def test_read_with_snapshot_positions_reports_where_snapshots_sat(test_domain):
    """The ``$all`` subscription's gap check counts the position of each skipped snapshot row as present."""
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    _write_snapshot(store, "user", "1")
    _write_event(store, "user-1", 1)
    _write_snapshot(store, "user", "2")

    messages, snapshot_positions = (
        test_domain.event_store._read_with_snapshot_positions("$all")
    )

    assert _ns(messages) == [0, 1]
    # Global positions are relative: Message DB does not restart them per test.
    first = messages[0].metadata.event_store.global_position
    assert [m.metadata.event_store.global_position for m in messages] == [
        first,
        first + 2,
    ]
    assert snapshot_positions == [first + 1, first + 3]
    assert _ns(test_domain.event_store.read("$all")) == _ns(messages)


def test_read_with_snapshot_positions_without_snapshots_reports_none(test_domain):
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    _write_event(store, "user-1", 1)

    messages, snapshot_positions = (
        test_domain.event_store._read_with_snapshot_positions("$all")
    )

    assert _ns(messages) == [0, 1]
    assert snapshot_positions == []


def test_read_with_snapshot_positions_leaves_out_a_snapshot_with_no_position(
    test_domain,
):
    store = test_domain.event_store._adapter
    _write_event(store, "user-1", 0)
    rows = store.get_all_messages()
    snapshot_rows = [
        {"type": "SNAPSHOT", "global_position": None},
        {"type": "SNAPSHOT"},
        {"type": "SNAPSHOT", "global_position": 7},
    ]

    with patch.object(
        test_domain.event_store, "_read_raw", return_value=rows + snapshot_rows
    ) as fake_read:
        messages, snapshot_positions = (
            test_domain.event_store._read_with_snapshot_positions("$all")
        )

    fake_read.assert_called_once()
    assert _ns(messages) == [0]
    assert snapshot_positions == [7]

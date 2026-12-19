import pytest

from protean.port.event_store import EventStoreCapabilities

pytestmark = pytest.mark.requires(EventStoreCapabilities.WRITE)


def _snapshot(adapter, stream_name: str, version: int) -> None:
    adapter.write_message(stream_name, "SNAPSHOT", {"_version": version})


def test_an_empty_store_has_no_snapshot_streams(adapter):
    assert adapter.snapshot_streams() == []


def test_a_store_with_only_events_has_no_snapshot_streams(adapter):
    adapter.write_message("user-1", "Registered", {"n": 1})

    assert adapter.snapshot_streams() == []


@pytest.mark.parametrize("prefix", ["", "test::"], ids=["plain", "prefixed"])
def test_lists_each_snapshot_stream_once_and_leaves_out_events(adapter, prefix):
    adapter.write_message(f"{prefix}user-1", "Registered", {"n": 1})
    _snapshot(adapter, f"{prefix}user:snapshot-1", 0)
    _snapshot(adapter, f"{prefix}user:snapshot-1", 0)

    assert adapter.snapshot_streams() == [f"{prefix}user:snapshot-1"]


def test_lists_a_snapshot_stream_whose_aggregate_stream_has_no_events(adapter):
    _snapshot(adapter, "user:snapshot-orphan", 0)

    assert adapter.snapshot_streams() == ["user:snapshot-orphan"]


def test_lists_the_snapshot_streams_sorted(adapter):
    # Written out of order, so a store that returns write order fails. The
    # case and punctuation make a locale collation order them differently from
    # code-point order.
    _snapshot(adapter, "user:snapshot-c", 0)
    _snapshot(adapter, "ab:snapshot-1", 0)
    _snapshot(adapter, "a:snapshot-z", 0)
    _snapshot(adapter, "order:snapshot-a", 0)
    _snapshot(adapter, "a-b:snapshot-1", 0)
    _snapshot(adapter, "B:snapshot-1", 0)
    _snapshot(adapter, "user:snapshot-a", 0)

    assert adapter.snapshot_streams() == [
        "B:snapshot-1",
        "a-b:snapshot-1",
        "a:snapshot-z",
        "ab:snapshot-1",
        "order:snapshot-a",
        "user:snapshot-a",
        "user:snapshot-c",
    ]


def test_leaves_out_an_event_stream_whose_name_holds_snapshot(adapter):
    adapter.write_message("user-snapshot-1", "Registered", {"n": 1})
    _snapshot(adapter, "user:snapshot-1", 0)

    assert adapter.snapshot_streams() == ["user:snapshot-1"]

from unittest.mock import patch

import pytest

from protean.exceptions import IncorrectUsageError
from protean.infra.event_store import _next_cursor

pytestmark = pytest.mark.eventstore

# A projection rebuild reads the whole stream on a cold load. A read with
# ``limit=1_000_000`` silently drops every row past the read cap, so ``read_all``
# pages instead.


def _metadata(stream_name, message_type, message_id):
    return {
        "domain": {"kind": "EVENT"},
        "headers": {"id": message_id, "type": message_type, "stream": stream_name},
    }


def _write_n(store, stream_name, count):
    for i in range(count):
        store.write_message(
            stream_name,
            "Ticked",
            {"n": i},
            _metadata(stream_name, "Ticked", f"{stream_name}-{i}"),
        )


def _global_positions(messages):
    return [m.metadata.event_store.global_position for m in messages]


def test_read_all_pages_across_boundary_no_gaps_no_dups(test_domain):
    store = test_domain.event_store._adapter
    page_size = 10
    _write_n(store, "counter-1", page_size + 5)

    paged = list(test_domain.event_store.read_all("$all", page_size=page_size))
    gpos = _global_positions(paged)

    assert len(gpos) == page_size + 5
    assert gpos == sorted(gpos)
    assert len(set(gpos)) == len(gpos)
    # The same messages a single uncapped read would return.
    baseline = _global_positions(test_domain.event_store.read("$all", limit=1_000_000))
    assert gpos == baseline


def test_read_all_exact_multiple_of_page_size(test_domain):
    # An empty page follows the last full page, where an off-by-one in the end condition
    # would drop the boundary row or loop.
    store = test_domain.event_store._adapter
    page_size = 5
    _write_n(store, "counter-1", page_size * 2)

    service = test_domain.event_store
    with patch.object(service, "_read_raw", wraps=service._read_raw) as spy:
        paged = list(service.read_all("$all", page_size=page_size))

    gpos = _global_positions(paged)
    assert len(gpos) == page_size * 2
    assert len(set(gpos)) == page_size * 2
    assert gpos == sorted(gpos)
    # Two full pages, then one empty read that signals the end.
    assert spy.call_count == 3


def test_read_all_stops_after_a_short_page(test_domain):
    store = test_domain.event_store._adapter
    page_size = 5
    _write_n(store, "counter-1", page_size * 2 + 2)

    service = test_domain.event_store
    with patch.object(service, "_read_raw", wraps=service._read_raw) as spy:
        paged = list(service.read_all("$all", page_size=page_size))

    assert len(paged) == page_size * 2 + 2
    # Two full pages, then the short page of two rows ends the read.
    assert spy.call_count == 3


def test_read_all_page_size_one(test_domain):
    # At this size a dropped ``+ 1`` in the cursor advance re-reads one row forever,
    # where a larger size only duplicates it.
    store = test_domain.event_store._adapter
    _write_n(store, "counter-1", 5)

    paged = list(test_domain.event_store.read_all("$all", page_size=1))
    gpos = _global_positions(paged)

    assert len(gpos) == 5
    assert gpos == sorted(gpos)
    assert len(set(gpos)) == 5


def test_read_all_empty_stream_yields_nothing_in_one_read(test_domain):
    service = test_domain.event_store
    with patch.object(service, "_read_raw", wraps=service._read_raw) as spy:
        result = list(service.read_all("$all", page_size=10))

    assert result == []
    assert spy.call_count == 1


def test_read_all_specific_stream_pages_by_position(test_domain):
    store = test_domain.event_store._adapter
    _write_n(store, "counter-1", 7)
    # A second stream in the same category must not leak into a specific read.
    _write_n(store, "counter-2", 4)

    paged = list(test_domain.event_store.read_all("counter-1", page_size=3))

    assert len(paged) == 7
    assert all(m.metadata.headers.stream == "counter-1" for m in paged)
    positions = [m.metadata.event_store.position for m in paged]
    assert positions == list(range(7))


def test_read_all_specific_stream_with_interleaved_writes(test_domain):
    # Writes alternate between two streams, so a ``global_position`` cursor would skip
    # rows of ``counter-1``.
    store = test_domain.event_store._adapter
    for i in range(6):
        _write_n(store, "counter-1", 1)
        if i < 4:
            _write_n(store, "counter-2", 1)

    paged = list(test_domain.event_store.read_all("counter-1", page_size=2))

    assert all(m.metadata.headers.stream == "counter-1" for m in paged)
    positions = [m.metadata.event_store.position for m in paged]
    assert positions == list(range(6))


def test_read_all_category_pages_by_global_position(test_domain):
    store = test_domain.event_store._adapter
    _write_n(store, "counter-1", 6)
    _write_n(store, "counter-2", 6)

    paged = list(test_domain.event_store.read_all("counter", page_size=5))
    gpos = _global_positions(paged)

    assert len(gpos) == 12
    assert gpos == sorted(gpos)
    assert len(set(gpos)) == 12


def test_read_all_category_excludes_other_categories(test_domain):
    store = test_domain.event_store._adapter
    _write_n(store, "counter-1", 4)
    _write_n(store, "other-1", 3)

    paged = list(test_domain.event_store.read_all("counter", page_size=2))

    assert len(paged) == 4
    assert all(m.metadata.headers.stream.startswith("counter-") for m in paged)


def test_read_all_defaults_to_all_stream(test_domain):
    store = test_domain.event_store._adapter
    _write_n(store, "counter-1", 3)

    assert len(list(test_domain.event_store.read_all())) == 3


@pytest.mark.parametrize("bad", [0, -1, 1.5, None])
def test_read_all_rejects_non_positive_page_size(test_domain, bad):
    # A bad page size would otherwise loop forever or raise a bare ``TypeError`` from
    # the adapter's row limit.
    store = test_domain.event_store

    with pytest.raises(IncorrectUsageError, match="page_size"):
        list(store.read_all("$all", page_size=bad))


def test_next_cursor_raises_when_position_absent():
    # The paging cursor cannot advance without a position, so the read would otherwise
    # loop forever or stop short.
    raw_message = {"type": "X", "data": {}, "metadata": {"headers": {"id": "1"}}}

    with pytest.raises(IncorrectUsageError, match="missing its position"):
        _next_cursor(raw_message, by_global_position=True)


def test_next_cursor_raises_when_chosen_position_is_none():
    # The row carries ``position`` and lacks ``global_position``, the field this read asks for.
    raw_message = {
        "type": "X",
        "data": {},
        "position": 3,
        "metadata": {"headers": {"id": "1"}},
    }

    with pytest.raises(IncorrectUsageError, match="missing its position"):
        _next_cursor(raw_message, by_global_position=True)

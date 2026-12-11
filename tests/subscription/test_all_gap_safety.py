"""Gap-safe checkpointing for a ``$all`` (cross-category) subscription.

The store assigns ``global_position``, a store-wide sequence, when it inserts a
row. The row becomes visible when its transaction commits. A per-category lock
serializes the writes within a category, so a category's own positions also
become visible in ascending order. Across categories, a lower position can
commit after a higher one. If a ``$all`` subscription advanced past the highest
position seen, it would skip the lower one without a warning.

The subscription holds at the first gap, its low-watermark. A rolled-back append
leaves a permanent hole. The subscription therefore abandons a gap that stays
unfilled longer than ``gap_timeout_seconds``. Some tests call
``_gap_safe_batch`` directly. Others run ``tick`` end to end on a simulated
gapped read. A real out-of-order commit across categories comes from a
concurrent Postgres ``bigserial`` store. The single-threaded memory store cannot
produce one, so the tests simulate the gap by controlling the read. The Postgres
behaviour was confirmed outside this suite.
"""

import logging
import time
from types import SimpleNamespace

import pytest

from protean.core.aggregate import BaseAggregate, apply
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils import Processing, checkpoint_trace, fqn
from protean.utils.mixins import handle


class Pinged(BaseEvent):
    id = Identifier()


class Thing(BaseAggregate):
    name = String()

    @apply
    def on_pinged(self, event: Pinged) -> None:
        pass


class AllHandler(BaseEventHandler):
    @handle(Pinged)
    def on_pinged(self, event: Pinged) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value
    test_domain.register(Thing, event_sourced=True)
    test_domain.register(Pinged, part_of=Thing)
    test_domain.register(AllHandler, stream_category="$all")
    test_domain.init(traverse=False)


@pytest.fixture
def all_subscription(test_domain):
    engine = Engine(test_domain, test_mode=True)
    return engine._subscriptions[fqn(AllHandler)]


def _msg(global_position: int):
    """Return a stand-in that carries only the attribute ``_gap_safe_batch`` reads."""
    return SimpleNamespace(
        metadata=SimpleNamespace(
            event_store=SimpleNamespace(global_position=global_position)
        )
    )


def _positions(messages):
    return [m.metadata.event_store.global_position for m in messages]


class TestGapSafeBatch:
    def test_contiguous_batch_is_returned_whole(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        out = sub._gap_safe_batch([_msg(1), _msg(2), _msg(3)])

        assert _positions(out) == [1, 2, 3]
        assert sub._gap_first_seen == {}

    def test_fresh_subscription_does_not_treat_position_zero_as_a_gap(
        self, all_subscription
    ):
        # ``global_position`` starts at 1. Waiting for a position 0 would stall a
        # fresh subscription.
        sub = all_subscription
        assert sub.current_position == -1

        out = sub._gap_safe_batch([_msg(1), _msg(2)])

        assert _positions(out) == [1, 2]
        assert sub._gap_first_seen == {}

    def test_records_without_a_global_position_are_dropped_and_logged(
        self, all_subscription, caplog
    ):
        sub = all_subscription
        sub.current_position = 0
        no_metadata = SimpleNamespace(metadata=None)

        with caplog.at_level(logging.WARNING):
            out = sub._gap_safe_batch([_msg(1), no_metadata, _msg(None), _msg(2)])

        assert _positions(out) == [1, 2]
        assert any(
            "Skipping 2 $all record(s) with no global_position" in r.getMessage()
            for r in caplog.records
        )

    def test_holds_at_the_first_gap(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        # Position 2 has not committed yet, and 3 has committed above it.
        out = sub._gap_safe_batch([_msg(1), _msg(3)])

        assert _positions(out) == [1]
        assert 2 in sub._gap_first_seen

    def test_resumes_contiguously_when_the_gap_fills(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        sub._gap_safe_batch([_msg(1), _msg(3)])  # Holds and records the gap at 2.
        sub.current_position = 1  # 1 was processed

        out = sub._gap_safe_batch([_msg(2), _msg(3)])  # 2 has now committed

        assert _positions(out) == [2, 3]
        assert sub._gap_first_seen == {}

    def test_abandons_a_gap_after_the_timeout(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0
        sub.gap_timeout_seconds = 5
        # The gap at 2 was first seen well beyond the timeout (a rolled-back
        # append that will never commit).
        sub._gap_first_seen = {2: time.monotonic() - 10}

        out = sub._gap_safe_batch([_msg(1), _msg(3)])

        # 2 is abandoned, so 3 is released past it.
        assert _positions(out) == [1, 3]
        assert sub._gap_first_seen == {}

    def test_abandoned_hole_sets_watermark_past_itself_without_a_message(
        self, all_subscription
    ):
        # No message comes with the abandoned hole, so ``tick`` advances the
        # cursor from the watermark. Otherwise the subscription would read the
        # hole again and abandon it again on every tick. A rolled-back
        # multi-event append would then stall the subscription.
        sub = all_subscription
        sub.current_position = 1
        sub.gap_timeout_seconds = 5
        # Hole 2 timed out, hole 3 has not, and position 4 is present.
        sub._gap_first_seen = {2: time.monotonic() - 10}

        out = sub._gap_safe_batch([_msg(4)])

        assert out == []  # 4 is held behind the not-yet-timed-out gap at 3
        assert sub._gap_watermark == 2  # watermark stepped past the abandoned hole 2
        assert 3 in sub._gap_first_seen  # still waiting on 3
        assert 2 not in sub._gap_first_seen

    def test_abandons_consecutive_holes_and_resumes(self, all_subscription):
        sub = all_subscription
        sub.current_position = 1
        sub.gap_timeout_seconds = 5
        old = time.monotonic() - 10
        sub._gap_first_seen = {2: old, 3: old}  # a rolled-back 2-event append

        out = sub._gap_safe_batch([_msg(4)])

        assert _positions(out) == [4]  # both holes abandoned, 4 released in order
        assert sub._gap_watermark == 4
        assert sub._gap_first_seen == {}

    def test_held_gap_timer_is_not_reset_across_ticks(self, all_subscription):
        """A held gap keeps its first-seen time across ticks, so it times out after ``gap_timeout_seconds``."""
        sub = all_subscription
        sub.current_position = 0

        sub._gap_safe_batch([_msg(1), _msg(3)])  # records the gap at 2
        first_seen = sub._gap_first_seen[2]

        sub._gap_safe_batch([_msg(3)])  # 2 still missing on the next tick

        assert sub._gap_first_seen[2] == first_seen  # not reset

    def test_does_not_abandon_before_the_timeout(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0
        sub.gap_timeout_seconds = 60
        # The gap at 2 was first seen just now, well inside the timeout.
        sub._gap_first_seen = {2: time.monotonic()}

        out = sub._gap_safe_batch([_msg(1), _msg(3)])

        assert _positions(out) == [1]  # still holding 3
        assert 2 in sub._gap_first_seen

    def test_empty_batch_clears_gap_state(self, all_subscription):
        sub = all_subscription
        sub._gap_first_seen = {2: time.monotonic()}

        out = sub._gap_safe_batch([])

        assert out == []
        assert sub._gap_first_seen == {}

    def test_gap_timeout_default_is_five_seconds(self, all_subscription):
        assert all_subscription.gap_timeout_seconds == 5


def _abandon_warnings(caplog):
    return [r for r in caplog.records if "Abandoning gap" in r.getMessage()]


class TestGapSafeBatchWithSnapshots:
    """A snapshot row takes a ``global_position``, and the read drops the row.

    The gap walk receives the snapshot positions and counts them as present.
    Otherwise a ``$all`` subscription waits ``gap_timeout_seconds`` at every
    snapshot and then logs it as an abandoned gap.
    """

    def test_snapshot_inside_the_batch_is_not_a_gap(self, all_subscription, caplog):
        sub = all_subscription
        sub.current_position = 0

        with caplog.at_level(logging.WARNING):
            out = sub._gap_safe_batch([_msg(1), _msg(3)], snapshot_positions=[2])

        assert _positions(out) == [1, 3]
        assert sub._gap_watermark == 3
        assert sub._gap_first_seen == {}
        assert _abandon_warnings(caplog) == []

    def test_snapshot_only_batch_moves_the_watermark_past_the_snapshots(
        self, all_subscription
    ):
        sub = all_subscription
        sub.current_position = 1

        out = sub._gap_safe_batch([], snapshot_positions=[2, 3])

        assert out == []
        assert sub._gap_watermark == 3
        assert sub._gap_first_seen == {}

    def test_snapshot_only_batch_above_a_hole_holds_at_the_hole(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        out = sub._gap_safe_batch([], snapshot_positions=[3])

        # 1 and 2 have not committed yet, so the snapshot at 3 cannot carry the
        # cursor past them.
        assert out == []
        assert sub._gap_watermark == 0
        assert list(sub._gap_first_seen) == [1]

    def test_held_gap_that_turns_out_to_be_a_snapshot_clears_its_timer(
        self, all_subscription
    ):
        sub = all_subscription
        sub.current_position = 0
        sub._gap_first_seen = {2: time.monotonic()}  # 2 held on an earlier tick

        out = sub._gap_safe_batch([_msg(1), _msg(3)], snapshot_positions=[2])

        assert _positions(out) == [1, 3]
        assert sub._gap_first_seen == {}

    def test_trailing_snapshot_moves_the_watermark_past_itself(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        out = sub._gap_safe_batch([_msg(1)], snapshot_positions=[2])

        assert _positions(out) == [1]
        assert sub._gap_watermark == 2

    def test_snapshot_does_not_mask_a_real_gap_next_to_it(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        out = sub._gap_safe_batch([_msg(1), _msg(4)], snapshot_positions=[2])

        # 2 is a snapshot and 3 is missing, so the batch holds at 3 with 4 behind it.
        assert _positions(out) == [1]
        assert sub._gap_watermark == 2
        assert 3 in sub._gap_first_seen

    def test_real_gap_next_to_a_snapshot_is_abandoned_after_the_timeout(
        self, all_subscription, caplog
    ):
        sub = all_subscription
        sub.current_position = 0
        sub.gap_timeout_seconds = 5
        sub._gap_first_seen = {3: time.monotonic() - 10}  # hole 3 timed out

        with caplog.at_level(logging.WARNING):
            out = sub._gap_safe_batch([_msg(1), _msg(4)], snapshot_positions=[2])

        assert _positions(out) == [1, 4]
        assert sub._gap_watermark == 4
        warnings = _abandon_warnings(caplog)
        assert len(warnings) == 1
        assert "global_position 3" in warnings[0].getMessage()

    def test_trace_reports_snapshot_positions_as_present(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        with checkpoint_trace.capture() as events:
            sub._gap_safe_batch([_msg(1), _msg(3)], snapshot_positions=[2])

        assert len(events) == 1
        assert sorted(events[0]["present"]) == [1, 2, 3]
        assert events[0]["abandoned"] == []
        assert events[0]["safe"] == 3


class TestGapSafeBatchTracing:
    """During a capture, ``_gap_safe_batch`` reports its raw advance to the trace recorder.

    The conformance check against ``specs/CheckpointTrace.tla`` reads that
    record. With no capture active, the batch records nothing. Its return value
    is the same in both cases.
    """

    def test_records_the_stranded_hold(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(1), _msg(3)])

        assert _positions(out) == [1]  # behaviour unchanged: held at the gap
        assert events == [{"cursor": 0, "present": [1, 3], "abandoned": [], "safe": 1}]

    def test_records_the_entry_cursor_when_it_is_non_zero(self, all_subscription):
        # The recorded ``cursor`` is the watermark the batch started from. The test
        # starts above the sequence floor, so it checks the ``cursor=entry_cursor``
        # binding with a value other than 0.
        sub = all_subscription
        sub.current_position = 5

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(6), _msg(8)])

        assert _positions(out) == [6]  # held at the gap above position 6
        assert len(events) == 1
        assert events[0]["cursor"] == 5
        assert events[0]["safe"] == 6
        assert sorted(events[0]["present"]) == [6, 8]

    def test_records_a_fresh_subscription_hold_at_the_0_floor(self, all_subscription):
        # A fresh subscription starts both watermarks at -1. When position 1 is
        # still an open gap in its first batch, ``cursor`` and ``safe`` are both -1
        # in the code. ``_gap_safe_batch`` clamps both to 0 in the recorded
        # event. The converter floors watermarks at 0 and starts its replay
        # cursor at 0, so it then accepts a real first-batch capture.
        sub = all_subscription
        assert sub.current_position == -1  # fresh, nothing processed yet

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(2), _msg(3)])

        assert _positions(out) == []  # held at the gap below position 2
        assert events == [{"cursor": 0, "present": [2, 3], "abandoned": [], "safe": 0}]

    def test_records_a_fresh_subscription_advance_with_only_the_cursor_floored(
        self, all_subscription
    ):
        # When a fresh subscription's first batch does advance, only ``cursor`` is
        # clamped (-1 to 0). ``safe`` carries the real watermark, so recording the
        # floor or the entry cursor as ``safe`` would fail here.
        sub = all_subscription
        assert sub.current_position == -1  # fresh, nothing processed yet

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(1), _msg(2)])

        assert _positions(out) == [1, 2]
        assert events == [{"cursor": 0, "present": [1, 2], "abandoned": [], "safe": 2}]

    def test_records_an_abandoned_hole(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0
        sub.gap_timeout_seconds = 5
        sub._gap_first_seen = {2: time.monotonic() - 10}  # hole 2 timed out

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(1), _msg(3)])

        assert _positions(out) == [1, 3]  # 2 abandoned, 3 released past it
        assert events == [{"cursor": 0, "present": [1, 3], "abandoned": [2], "safe": 3}]

    def test_records_a_contiguous_drain(self, all_subscription):
        sub = all_subscription
        sub.current_position = 0

        with checkpoint_trace.capture() as events:
            out = sub._gap_safe_batch([_msg(1), _msg(2), _msg(3)])

        assert _positions(out) == [1, 2, 3]
        assert events == [
            {"cursor": 0, "present": [1, 2, 3], "abandoned": [], "safe": 3}
        ]

    def test_does_not_record_when_no_capture_is_active(
        self, all_subscription, monkeypatch
    ):
        sub = all_subscription
        sub.current_position = 0
        calls: list[dict] = []
        monkeypatch.setattr(
            checkpoint_trace, "record", lambda **kwargs: calls.append(kwargs)
        )

        # With no capture in progress, the batch skips the emit and ``record`` never runs.
        out = sub._gap_safe_batch([_msg(1), _msg(3)])

        assert _positions(out) == [1]  # return value unchanged, record never fired
        assert calls == []


@pytest.mark.asyncio
async def test_get_next_batch_applies_gap_safety_for_all(all_subscription, monkeypatch):
    sub = all_subscription
    sub.current_position = 0

    def fake_read(stream_name, position, limit):
        assert stream_name == "$all"
        return [_msg(1), _msg(3)], []  # 2 is missing

    monkeypatch.setattr(sub.event_store, "_read_with_snapshot_positions", fake_read)

    batch = await sub.get_next_batch_of_messages()

    assert _positions(batch) == [1]  # held behind the gap at 2
    assert 2 in sub._gap_first_seen


@pytest.mark.asyncio
async def test_get_next_batch_does_not_gate_a_single_category(
    all_subscription, monkeypatch
):
    """Only a ``$all`` read goes through the low-watermark.

    Within a category, the store assigns ``global_position`` in commit order.
    MessageDB holds a per-category advisory write lock. The memory store is
    single-threaded. A category read therefore never carries a gap. The gapped
    ``[1, 3]`` input exists only to show that the gap logic stays off: a real
    category read cannot produce it.
    """
    sub = all_subscription
    sub.stream_category = "thing"  # a specific category, not $all
    sub.current_position = 0

    monkeypatch.setattr(
        sub.event_store,
        "read",
        lambda stream_name, position, limit: [_msg(1), _msg(3)],
    )

    batch = await sub.get_next_batch_of_messages()

    assert _positions(batch) == [1, 3]  # returned whole; the gap logic never runs
    assert sub._gap_first_seen == {}


@pytest.mark.asyncio
async def test_tick_holds_at_gap_then_resumes_in_order(
    all_subscription, test_domain, monkeypatch
):
    # The test simulates the gap by controlling what the store read returns. The
    # memory store assigns ``global_position`` contiguously, so it cannot produce
    # a real gap across categories. A concurrent Postgres ``bigserial`` store
    # produces such a gap, as confirmed outside this suite. The events themselves
    # are real.
    sub = all_subscription

    # Three real events at global_positions 1, 2, 3.
    thing = Thing(id="t1", name="thing")
    for _ in range(3):
        thing.raise_(Pinged(id="t1"))
        test_domain.event_store.append(thing._events[-1])
    events = test_domain.event_store.read("$all")
    assert [e.metadata.event_store.global_position for e in events] == [1, 2, 3]

    # The test records each position the subscription advances past. That record
    # shows gap safety under both sync and async dispatch.
    consumed: list[int] = []
    original_update = sub.update_read_position

    async def record(position):
        consumed.append(position)
        return await original_update(position)

    monkeypatch.setattr(sub, "update_read_position", record)

    # On tick 1, position 2 has not committed yet, so the read returns [1, 3].
    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: ([events[0], events[2]], []),
    )
    await sub.tick()

    # The subscription holds position 3 behind the gap at position 2.
    assert consumed == [1]
    assert sub.current_position == 1

    # On tick 2, position 2 has committed, so the read returns [2, 3].
    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: ([events[1], events[2]], []),
    )
    await sub.tick()

    assert consumed == [1, 2, 3]  # resumes in order, nothing skipped
    assert sub.current_position == 3


@pytest.mark.asyncio
async def test_durable_position_is_not_written_past_a_gap(
    all_subscription, test_domain, monkeypatch
):
    # After a crash, the subscription resumes from before the gap and reads the
    # late commit.
    sub = all_subscription
    sub.position_update_interval = 1  # persist on every consumed position

    thing = Thing(id="t1", name="thing")
    for _ in range(3):
        thing.raise_(Pinged(id="t1"))
        test_domain.event_store.append(thing._events[-1])
    events = test_domain.event_store.read("$all")

    # Position 2 is missing, so the subscription processes 1 and holds.
    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: ([events[0], events[2]], []),
    )
    await sub.tick()

    # The durable position is 1, below the gap.
    assert await sub.fetch_last_position() == 1


@pytest.mark.asyncio
async def test_tick_steps_over_an_abandoned_gap_with_no_message(
    all_subscription, monkeypatch
):
    # The returned batch is empty, so ``process_batch`` cannot advance the cursor.
    # A rolled-back multi-event append would otherwise stall the subscription.
    sub = all_subscription
    sub.current_position = 1
    sub.gap_timeout_seconds = 5
    sub._gap_first_seen = {2: time.monotonic() - 10}  # hole 2 timed out
    # Read exposes only position 4: hole 2 (timed out) and hole 3 (still held).
    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: ([_msg(4)], []),
    )

    await sub.tick()

    assert sub.current_position == 2  # stepped past abandoned hole 2, held at 3
    assert 3 in sub._gap_first_seen


@pytest.mark.asyncio
async def test_tick_does_not_advance_past_unprocessed_messages_on_interruption(
    all_subscription, test_domain, monkeypatch
):
    # The cursor never jumps to the watermark, so the next tick reads the
    # unprocessed tail again.
    sub = all_subscription

    thing = Thing(id="t1", name="thing")
    for _ in range(3):
        thing.raise_(Pinged(id="t1"))
        test_domain.event_store.append(thing._events[-1])
    events = test_domain.event_store.read("$all")  # positions 1, 2, 3

    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: (list(events), []),
    )

    # A failure on the second position update stands in for a transient write
    # or Redis error partway through the batch.
    original = sub.update_read_position
    seen: list[int] = []

    async def failing_update(position):
        seen.append(position)
        if len(seen) == 2:
            raise RuntimeError("simulated mid-batch failure")
        return await original(position)

    monkeypatch.setattr(sub, "update_read_position", failing_update)

    with pytest.raises(RuntimeError):
        await sub.tick()

    # Only position 1 was fully processed. The cursor stays below the watermark
    # (3), so the next tick reads positions 2 and 3 again.
    assert sub.current_position == 1


@pytest.mark.asyncio
async def test_tick_steps_over_a_real_snapshot_without_waiting(
    all_subscription, test_domain, caplog, monkeypatch
):
    # The test runs on the memory store with no read patched. The snapshot row
    # takes a ``global_position`` in ``$all``.
    sub = all_subscription
    store = test_domain.event_store

    consumed: list[int] = []
    original_update = sub.update_read_position

    async def record(position):
        consumed.append(position)
        return await original_update(position)

    monkeypatch.setattr(sub, "update_read_position", record)

    thing = Thing(id="t1", name="thing")
    thing.raise_(Pinged(id="t1"))
    store.append(thing._events[-1])
    store.create_snapshot(Thing, "t1")
    thing.raise_(Pinged(id="t1"))
    store.append(thing._events[-1])

    raw = store._adapter.get_all_messages()
    snapshot_rows = [row for row in raw if row["type"] == "SNAPSHOT"]
    assert len(snapshot_rows) == 1
    event_positions = [
        row["global_position"] for row in raw if row["type"] != "SNAPSHOT"
    ]
    snapshot_position = snapshot_rows[0]["global_position"]
    assert event_positions[0] < snapshot_position < event_positions[1]

    with caplog.at_level(logging.WARNING):
        had_work = await sub.tick()

    assert had_work is True
    # Each event was processed and carried the cursor forward in turn.
    assert consumed == event_positions
    assert sub.current_position == max(row["global_position"] for row in raw)
    assert sub._gap_first_seen == {}
    assert _abandon_warnings(caplog) == []


@pytest.mark.asyncio
async def test_tick_past_only_snapshot_rows_counts_as_activity(
    all_subscription, test_domain
):
    # The tick resets the idle wait, so the subscription reads the next rows at
    # once and skips the backoff.
    sub = all_subscription
    sub.messages_per_tick = 2
    store = test_domain.event_store
    for identifier in ("t1", "t2"):
        thing = Thing(id=identifier, name="thing")
        thing.raise_(Pinged(id=identifier))
        store.append(thing._events[-1])
    store.create_snapshot(Thing, "t1")
    store.create_snapshot(Thing, "t2")

    await sub.tick()  # the two events
    backoff = sub._synced_backoff()
    backoff.on_idle()
    assert backoff.current > 0

    had_work = await sub.tick()  # only the two snapshot rows

    assert had_work is True
    assert sub.current_position == 4
    assert backoff.current == sub.tick_interval


@pytest.mark.asyncio
async def test_tick_held_at_a_gap_counts_as_idle(all_subscription, monkeypatch):
    """A read held at a gap does not move the cursor, so the tick is idle."""
    sub = all_subscription
    sub.current_position = 0
    monkeypatch.setattr(
        sub.event_store,
        "_read_with_snapshot_positions",
        lambda *a, **k: ([_msg(2)], [3]),
    )

    had_work = await sub.tick()

    assert had_work is False
    assert sub.current_position == 0
    assert sub._synced_backoff().current > 0


@pytest.mark.asyncio
async def test_tick_past_messages_the_origin_filter_drops_counts_as_activity(
    all_subscription, test_domain
):
    sub = all_subscription
    sub.origin_stream = "no-such-stream"
    store = test_domain.event_store
    for identifier in ("t1", "t2"):
        thing = Thing(id=identifier, name="thing")
        thing.raise_(Pinged(id=identifier))
        store.append(thing._events[-1])
    backoff = sub._synced_backoff()
    backoff.on_idle()
    assert backoff.current > 0

    had_work = await sub.tick()

    assert had_work is True
    assert sub.current_position == 2
    assert backoff.current == sub.tick_interval

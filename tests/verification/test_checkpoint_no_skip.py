"""Check that a checkpoint never skips a committed event, over randomized commit interleavings.

``global_position`` is assigned in order and committed possibly out of order
across categories, so a lower position can become visible after a higher one. A
``$all`` subscription must keep its checkpoint below every uncommitted position.
Otherwise it skips that position when the position commits.

A Hypothesis ``RuleBasedStateMachine`` models the store as two sets: ``committed``
(visible) and ``pending`` (assigned and not yet committed, a live gap). It also
tracks the committed positions that hold snapshot rows. The read drops those rows
and passes their positions to ``_gap_safe_batch``. The machine drives the real
``EventStoreSubscription._gap_safe_batch`` and the cursor advance its ``tick``
performs. ``gap_timeout_seconds`` is effectively infinite, so only a commit
resolves a gap and no gap is abandoned. This isolates the no-skip guarantee. The
unit tests in ``tests/subscription/test_all_gap_safety.py`` cover timeout-based
abandonment of rolled-back positions.

Two invariants hold after every step:

* No skip: while any position is pending, the cursor stays strictly below the
  lowest pending one.
* Delivered contiguity: every committed position at or below the cursor has been
  delivered.
"""

import pytest
from hypothesis import HealthCheck
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from tests.verification.strategies import (
    build_all_subscription,
    message_at,
    verification_domain,
)

pytestmark = pytest.mark.no_test_domain

_INFINITE_TIMEOUT = 10**9

# Examples reuse one subscription and reset it, so Hypothesis does not rebuild the
# engine for every run. ``_gap_safe_batch`` is pure, so reuse after a reset is safe.
_subscription = build_all_subscription()


class CheckpointNoSkip(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.sub = _subscription
        self.sub.current_position = -1
        self.sub.messages_since_last_position_write = 0
        self.sub._gap_first_seen = {}
        self.sub._gap_watermark = -1
        self.sub.gap_timeout_seconds = _INFINITE_TIMEOUT

        self.next_position = 1
        self.pending: set[int] = set()
        self.committed: list[int] = []
        # Committed positions that hold a snapshot row.
        self.snapshots: set[int] = set()
        self.delivered: set[int] = set()

    @rule()
    def commit_in_order(self):
        self.committed.append(self.next_position)
        self.next_position += 1

    @rule()
    def commit_snapshot(self):
        self.committed.append(self.next_position)
        self.snapshots.add(self.next_position)
        self.next_position += 1

    @rule()
    def assign_gap(self):
        self.pending.add(self.next_position)
        self.next_position += 1

    @rule(data=st.data())
    @precondition(lambda self: bool(self.pending))
    def commit_pending(self, data):
        """Commit a held position after positions assigned later became visible."""
        position = data.draw(st.sampled_from(sorted(self.pending)))
        self.pending.discard(position)
        self.committed.append(position)
        if data.draw(st.booleans()):
            self.snapshots.add(position)

    @rule()
    def tick(self):
        """Feed the visible positions above the cursor to ``_gap_safe_batch``.

        The cursor then advances exactly as the subscription's ``tick`` advances it.
        """
        visible = sorted(p for p in self.committed if p > self.sub.current_position)
        returned = self.sub._gap_safe_batch(
            [message_at(p) for p in visible if p not in self.snapshots],
            snapshot_positions=[p for p in visible if p in self.snapshots],
        )
        for message in returned:
            position = message.metadata.event_store.global_position
            self.sub.current_position = position
            self.delivered.add(position)
        # This mirrors the step in ``tick`` that moves past abandoned holes. Under
        # the infinite gap timeout no hole is abandoned, so the watermark never
        # passes the delivered frontier here.
        self.sub.current_position = max(
            self.sub.current_position, self.sub._gap_watermark
        )

        # A drain with no gaps must reach the committed frontier in one tick. This
        # catches a regression where the batch stops yielding and the safety
        # invariants pass with a frozen cursor and nothing delivered.
        if self.committed and not self.pending:
            assert self.sub.current_position == max(self.committed), (
                f"cursor {self.sub.current_position} did not drain to the "
                f"committed frontier {max(self.committed)} with no open gaps"
            )

    @invariant()
    def cursor_never_passes_a_pending_position(self):
        if self.pending:
            assert self.sub.current_position < min(self.pending), (
                f"cursor {self.sub.current_position} advanced past a pending "
                f"position; pending={sorted(self.pending)}"
            )

    @invariant()
    def every_committed_position_below_cursor_is_delivered(self):
        due = {
            p
            for p in self.committed
            if p <= self.sub.current_position and p not in self.snapshots
        }
        assert due <= self.delivered, (
            f"committed positions {sorted(due - self.delivered)} at or below "
            f"cursor {self.sub.current_position} were never delivered"
        )


CheckpointNoSkip.TestCase.settings = hypothesis_settings(
    max_examples=200,
    deadline=None,
    stateful_step_count=40,
    suppress_health_check=[HealthCheck.too_slow],
)
TestCheckpointNoSkip = CheckpointNoSkip.TestCase


def test_no_gaps_delivers_every_committed_position():
    """Guard against a no-skip invariant that a subscription delivering nothing satisfies."""
    with verification_domain.domain_context():
        sub = build_all_subscription()
        sub.current_position = -1
        sub._gap_first_seen = {}
        sub._gap_watermark = -1

        committed = list(range(1, 8))
        returned = sub._gap_safe_batch([message_at(p) for p in committed])
        delivered = [m.metadata.event_store.global_position for m in returned]

        assert delivered == committed

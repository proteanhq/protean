"""Tests of `_deadline_exceeded_after` under a frozen domain clock.

The retry loop stops before an attempt that would start past the in-context
command's deadline. The function reads "now" from the active domain's clock. A
frozen clock makes the decision deterministic. A test can then reach the
exact-instant boundary. A wall-clock test cannot reach it.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from protean.utils.eventing import MessageHeaders
from protean.utils.globals import g
from protean.utils.mixins import _deadline_exceeded_after
from tests.shared import FrozenClock

T0 = datetime(2030, 6, 1, 12, 0, 0, tzinfo=UTC)
# A deadline in the real past. The wall clock is already beyond it, so only a
# clock frozen before it gives a "not exceeded" verdict.
PAST = datetime(2020, 6, 1, 12, 0, 0, tzinfo=UTC)


def _set_in_context_message(deadline):
    headers = MessageHeaders(deadline=deadline)
    g.message_in_context = SimpleNamespace(metadata=SimpleNamespace(headers=headers))


@pytest.fixture
def frozen_domain(test_domain):
    test_domain.clock = FrozenClock(T0)
    yield test_domain
    g.pop("message_in_context", None)


class TestDeadlineExceededAfterBoundary:
    def test_next_attempt_before_deadline_is_not_exceeded(self, frozen_domain):
        _set_in_context_message(T0 + timedelta(seconds=10))
        assert _deadline_exceeded_after(9) is False

    def test_next_attempt_past_deadline_is_exceeded(self, frozen_domain):
        _set_in_context_message(T0 + timedelta(seconds=10))
        assert _deadline_exceeded_after(11) is True

    def test_next_attempt_at_exact_deadline_is_not_exceeded(self, frozen_domain):
        _set_in_context_message(T0 + timedelta(seconds=10))
        # The function compares with a strict `>`, so an attempt that starts at
        # the deadline is in time.
        assert _deadline_exceeded_after(10) is False


class TestDeadlineExceededAfterSeamDivergence:
    """Cases where the frozen clock and the wall clock give different verdicts.

    `T0` is in the future, so the boundary tests above also pass under a bare
    `datetime.now()`. Here the deadline is in the real past, and the clock is
    frozen before it. The function returns False only under the frozen clock.
    If the function stops reading `_domain_now()`, these tests fail.
    """

    @pytest.fixture
    def frozen_past_domain(self, test_domain):
        test_domain.clock = FrozenClock(PAST)
        yield test_domain
        g.pop("message_in_context", None)

    def test_before_past_deadline_is_not_exceeded_only_under_clock(
        self, frozen_past_domain
    ):
        _set_in_context_message(PAST + timedelta(seconds=10))
        assert _deadline_exceeded_after(9) is False

    def test_at_exact_past_deadline_is_not_exceeded_only_under_clock(
        self, frozen_past_domain
    ):
        _set_in_context_message(PAST + timedelta(seconds=10))
        assert _deadline_exceeded_after(10) is False


class TestDeadlineExceededAfterFallbacks:
    def test_no_in_context_message_is_unconstrained(self, frozen_domain):
        g.pop("message_in_context", None)
        assert _deadline_exceeded_after(9999) is False

    def test_message_without_deadline_is_unconstrained(self, frozen_domain):
        _set_in_context_message(None)
        assert _deadline_exceeded_after(9999) is False

    @pytest.mark.no_test_domain
    def test_no_active_domain_context_is_unconstrained(self):
        # With no domain context, the message context read raises. The function
        # then leaves the retry path unconstrained.
        assert _deadline_exceeded_after(9999) is False


class TestDeadlineContextRead:
    def test_an_unexpected_error_reading_g_propagates(self, monkeypatch):
        from protean.utils import mixins

        class _BrokenGlobals:
            def get(self, name):
                raise RuntimeError("broken context")

        monkeypatch.setattr(mixins, "g", _BrokenGlobals())

        with pytest.raises(RuntimeError, match="broken context"):
            _deadline_exceeded_after(1)

from datetime import UTC, datetime, timedelta

from protean.domain import Domain
from protean.utils import Clock, SystemClock


class TestDefaultClock:
    def test_domain_has_a_system_clock_by_default(self):
        domain = Domain(name="Clocked")
        assert isinstance(domain.clock, SystemClock)

    def test_default_clock_returns_tz_aware_utc_now(self):
        domain = Domain(name="Clocked")

        before = datetime.now(UTC)
        value = domain.clock.now()
        after = datetime.now(UTC)

        assert value.tzinfo is not None
        assert value.utcoffset() == timedelta(0)
        assert before <= value <= after

    def test_default_clock_satisfies_the_clock_protocol(self):
        domain = Domain(name="Clocked")
        assert isinstance(domain.clock, Clock)


class TestClockSeam:
    def test_clock_and_system_clock_are_importable_from_public_surface(self):
        # Tests and integrations import Clock and SystemClock to inject a stub
        # clock.
        from protean.utils import Clock as ImportedClock
        from protean.utils import SystemClock as ImportedSystemClock

        assert ImportedClock is Clock
        assert ImportedSystemClock is SystemClock

    def test_injected_clock_replaces_the_default(self):
        domain = Domain(name="Clocked")
        frozen = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

        class _Fixed:
            def now(self):
                return frozen

        domain.clock = _Fixed()
        assert domain.clock.now() == frozen

    def test_system_clock_now_matches_datetime_now(self):
        # SystemClock matches datetime.now(UTC) down to the tzinfo object, so the
        # default clock changes no behaviour.
        before = datetime.now(UTC)
        value = SystemClock().now()
        after = datetime.now(UTC)
        assert value.tzinfo is UTC
        assert before <= value <= after


class TestDomainNowNormalizesInjectedClock:
    # A stub clock may return a naive datetime, as a database round trip might.
    # _domain_now makes the reading timezone-aware UTC, so an injected clock is
    # as safe as datetime.now(UTC).

    def test_naive_clock_reading_is_made_tz_aware(self, test_domain):
        from protean.utils.globals import _domain_now

        naive = datetime(2026, 1, 1, 12, 0, 0)

        class _NaiveClock:
            def now(self):
                return naive

        test_domain.clock = _NaiveClock()

        resolved = _domain_now()

        assert resolved.tzinfo is not None
        assert resolved.utcoffset() == timedelta(0)
        assert resolved == naive.replace(tzinfo=UTC)

    def test_explicit_naive_now_is_made_tz_aware(self):
        # _domain_now makes an explicit naive now timezone-aware UTC, the same
        # way as a clock reading. The outbox processor passes now. Its deadline
        # and lock comparisons and its serialized timestamps then always get an
        # aware value.
        from protean.utils.globals import _domain_now

        naive = datetime(2026, 1, 1, 12, 0, 0)

        resolved = _domain_now(naive)

        assert resolved.tzinfo is not None
        assert resolved == naive.replace(tzinfo=UTC)

    def test_explicit_aware_now_is_returned_unchanged(self):
        from protean.utils.globals import _domain_now

        aware = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

        assert _domain_now(aware) == aware

    def test_falls_back_to_real_utc_without_a_domain_context(self):
        # A plain script, or a worker before bootstrap, has no domain context and
        # so no clock.
        from protean.utils.globals import _domain_context_stack, _domain_now

        # The autouse fixtures push domain contexts, so the test suspends them
        # for the call.
        suspended = []
        while _domain_context_stack.top is not None:
            suspended.append(_domain_context_stack.pop())
        try:
            before = datetime.now(UTC)
            resolved = _domain_now()
            after = datetime.now(UTC)
        finally:
            for ctx in reversed(suspended):
                _domain_context_stack.push(ctx)

        assert resolved.tzinfo is not None
        assert before <= resolved <= after

    def test_no_warning_without_a_domain_context(self):
        import warnings

        from protean.utils.globals import _domain_context_stack, _domain_now

        suspended = []
        while _domain_context_stack.top is not None:
            suspended.append(_domain_context_stack.pop())
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                _domain_now()
        finally:
            for ctx in reversed(suspended):
                _domain_context_stack.push(ctx)

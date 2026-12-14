# The handler registry is a ``set``, and an architecture decision record
# (ADR-0031) leaves its order unspecified. Tests that dispatch through
# ``_handle`` therefore assert in any order. Some tests call
# ``_dispatch_handlers`` with an explicit list. The list fixes which methods run
# after a failure.

import logging

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import Identifier, String
from protean.utils.globals import current_uow
from protean.utils.mixins import _carry_discarded_failures, handle

ran: list[str] = []
seen_uows: list[UnitOfWork | None] = []


class OneFailed(Exception): ...


class AnotherFailed(Exception): ...


class Order(BaseAggregate):
    name: String()


class Placed(BaseEvent):
    order_id: Identifier()


class OneSiblingFails(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")
        raise OneFailed("beta could not do its part")

    @handle(Placed)
    def gamma(self, event: Placed) -> None:
        ran.append("gamma")


class TwoSiblingsFail(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")
        raise OneFailed("alpha could not do its part")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")
        raise AnotherFailed("beta could not do its part either")

    @handle(Placed)
    def gamma(self, event: Placed) -> None:
        ran.append("gamma")


class NoSiblingFails(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")


class SiblingsRecordTheirUnitOfWork(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        seen_uows.append(current_uow._get_current_object())

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        seen_uows.append(current_uow._get_current_object())


class SiblingRaisesBaseException(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")
        raise KeyboardInterrupt("operator stopped the process")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")


class TwoSiblingsConflict(BaseEventHandler):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")
        raise ExpectedVersionError("alpha lost the race")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")
        raise ExpectedVersionError("beta lost the race")


class MixedFailures(BaseEventHandler):
    @handle(Placed)
    def plain(self, event: Placed) -> None:
        ran.append("plain")
        raise OneFailed("plain could not do its part")

    @handle(Placed)
    def conflicting(self, event: Placed) -> None:
        ran.append("conflicting")
        raise ExpectedVersionError("conflicting lost the race")


class MixedInterrupt(BaseEventHandler):
    @handle(Placed)
    def plain(self, event: Placed) -> None:
        ran.append("plain")
        raise OneFailed("plain could not do its part")

    @handle(Placed)
    def interrupting(self, event: Placed) -> None:
        ran.append("interrupting")
        raise KeyboardInterrupt("operator stopped the process")


class Unprintable(Exception):
    """Failure whose ``__str__`` raises, as a detached ORM row's can."""

    def __str__(self) -> str:
        raise RuntimeError("str exploded")


class UnprintableThenInterrupt(BaseEventHandler):
    @handle(Placed)
    def unprintable(self, event: Placed) -> None:
        ran.append("unprintable")
        raise Unprintable()

    @handle(Placed)
    def interrupting(self, event: Placed) -> None:
        ran.append("interrupting")
        raise KeyboardInterrupt("operator stopped the process")


class OrderSummary(BaseProjection):
    order_id: Identifier(identifier=True)
    name: String()


class SummaryProjector(BaseProjector):
    @handle(Placed)
    def alpha(self, event: Placed) -> None:
        ran.append("alpha")
        raise OneFailed("alpha could not do its part")

    @handle(Placed)
    def beta(self, event: Placed) -> None:
        ran.append("beta")


@pytest.fixture(autouse=True)
def registered_domain(test_domain):
    ran.clear()
    seen_uows.clear()
    test_domain.register(Order)
    test_domain.register(Placed, part_of=Order)
    test_domain.register(OneSiblingFails, part_of=Order)
    test_domain.register(TwoSiblingsFail, part_of=Order)
    test_domain.register(NoSiblingFails, part_of=Order)
    test_domain.register(SiblingsRecordTheirUnitOfWork, part_of=Order)
    test_domain.register(SiblingRaisesBaseException, part_of=Order)
    test_domain.register(TwoSiblingsConflict, part_of=Order)
    test_domain.register(MixedFailures, part_of=Order)
    test_domain.register(MixedInterrupt, part_of=Order)
    test_domain.register(UnprintableThenInterrupt, part_of=Order)
    test_domain.register(OrderSummary)
    test_domain.register(
        SummaryProjector, projector_for=OrderSummary, aggregates=[Order]
    )
    test_domain.init(traverse=False)
    return test_domain


class TestSiblingsAllRun:
    def test_a_failing_method_does_not_skip_the_ones_after_it(self):
        # Through ``_handle`` the failing method could run last. Every sibling
        # would then run, even under a dispatcher that stops on the first
        # exception. With the failure first in an ordered list, that dispatcher
        # never reaches the methods after it.
        ordered = [OneSiblingFails.beta, OneSiblingFails.alpha, OneSiblingFails.gamma]

        with pytest.raises(OneFailed):
            OneSiblingFails._dispatch_handlers(ordered, Placed(order_id="1"))

        assert ran == ["beta", "alpha", "gamma"]

    def test_siblings_run_when_two_fail(self):
        with pytest.raises(ExceptionGroup):
            TwoSiblingsFail._handle(Placed(order_id="1"))

        assert sorted(ran) == ["alpha", "beta", "gamma"]

    def test_nothing_is_raised_when_every_sibling_succeeds(self):
        NoSiblingFails._handle(Placed(order_id="1"))

        assert sorted(ran) == ["alpha", "beta"]

    def test_a_projector_isolates_its_siblings_too(self):
        # Through ``_handle`` the failing method runs first only about half the
        # time. The ordered list makes the scenario deterministic as well as the
        # assertion.
        ordered = [SummaryProjector.alpha, SummaryProjector.beta]

        with pytest.raises(OneFailed):
            SummaryProjector._dispatch_handlers(ordered, Placed(order_id="1"))

        assert ran == ["alpha", "beta"]


class TestEachSiblingHasItsOwnUnitOfWork:
    def test_each_sibling_runs_in_a_separate_unit_of_work(self):
        SiblingsRecordTheirUnitOfWork._handle(Placed(order_id="1"))

        first, second = seen_uows
        assert isinstance(first, UnitOfWork)
        assert isinstance(second, UnitOfWork)
        assert first is not second


class TestHowFailuresSurface:
    def test_a_single_failure_propagates_unchanged(self):
        # A ``handle_error`` override and the engine's ``except`` match on the
        # exception type, so dispatch has to raise the original type.
        with pytest.raises(OneFailed) as exc_info:
            OneSiblingFails._handle(Placed(order_id="1"))

        assert str(exc_info.value) == "beta could not do its part"

    def test_several_failures_are_raised_together(self):
        with pytest.raises(ExceptionGroup) as exc_info:
            TwoSiblingsFail._handle(Placed(order_id="1"))

        group = exc_info.value
        assert len(group.exceptions) == 2
        assert {type(exc) for exc in group.exceptions} == {OneFailed, AnotherFailed}
        assert {str(exc) for exc in group.exceptions} == {
            "alpha could not do its part",
            "beta could not do its part either",
        }
        # The message names the handler and the event, because an operator sees
        # the group in the engine's failure log.
        assert "TwoSiblingsFail" in str(group)
        assert "Placed" in str(group)
        assert "2 handler methods failed" in str(group)


class TestVersionConflictsAreNotCollected:
    """A version conflict ends dispatch of one handler class's methods.

    Under async processing the engine redelivers a message that hit a conflict,
    and every sibling method runs again. The conflict therefore propagates on
    its own, outside an exception group.
    """

    def test_a_conflict_is_not_grouped_with_another_conflict(self):
        with pytest.raises(ExpectedVersionError) as exc_info:
            TwoSiblingsConflict._handle(Placed(order_id="1"))

        assert not isinstance(exc_info.value, ExceptionGroup)

    def test_a_conflict_propagates_past_an_already_collected_failure(self):
        ordered = [MixedFailures.plain, MixedFailures.conflicting]

        with pytest.raises(ExpectedVersionError) as exc_info:
            MixedFailures._dispatch_handlers(ordered, Placed(order_id="1"))

        # This path skips ``handle_error``, as the interrupt path does, so
        # dispatch adds the collected failure to the conflict's notes.
        notes = getattr(exc_info.value, "__notes__", [])
        assert notes and "plain could not do its part" in notes[0]

        # The version-retry loop inside ``@handle`` re-runs ``conflicting`` until
        # it reaches its retry limit. ``conflicting`` can therefore appear more
        # than once.
        assert ran[0] == "plain"
        assert set(ran) == {"plain", "conflicting"}


class TestBaseExceptionsStopDispatch:
    def test_a_base_exception_stops_dispatch_instead_of_being_collected(self):
        # Through ``_handle`` this test could not fail. The single-failure path
        # re-raises a lone collected ``KeyboardInterrupt``, so an ``except``
        # widened to ``BaseException`` would still pass ``pytest.raises``. The
        # raising method runs first. ``beta`` runs only when dispatch goes on
        # after the interrupt.
        ordered = [
            SiblingRaisesBaseException.alpha,
            SiblingRaisesBaseException.beta,
        ]

        with pytest.raises(KeyboardInterrupt):
            SiblingRaisesBaseException._dispatch_handlers(ordered, Placed(order_id="1"))

        assert ran == ["alpha"]

    def test_failures_collected_before_it_are_not_lost(self):
        # The engine catches ``Exception``, so ``handle_error`` never runs on
        # this path. Dispatch adds each failure collected before the interrupt to
        # the interrupt's notes, or no code would report it.
        ordered = [MixedInterrupt.plain, MixedInterrupt.interrupting]

        with pytest.raises(KeyboardInterrupt) as exc_info:
            MixedInterrupt._dispatch_handlers(ordered, Placed(order_id="1"))

        notes = getattr(exc_info.value, "__notes__", [])
        assert notes, "the discarded failure left no trace on the interrupt"
        assert "plain could not do its part" in notes[0]
        assert "MixedInterrupt" in notes[0]

    def test_an_unprintable_failure_does_not_replace_the_interrupt(self):
        # Dispatch adds the notes on a best-effort basis. When a collected
        # failure's ``__str__`` raises, dispatch still raises the interrupt. If
        # the ``__str__`` error replaced the interrupt, the engine would keep
        # running.
        ordered = [
            UnprintableThenInterrupt.unprintable,
            UnprintableThenInterrupt.interrupting,
        ]

        with pytest.raises(KeyboardInterrupt):
            UnprintableThenInterrupt._dispatch_handlers(ordered, Placed(order_id="1"))


class TestTheDiscardedFailureNoteIsBounded:
    """The note has a length limit, because this path is already failing.

    A handler can register many methods for one event, so the note's length must
    not grow with the number of failures.
    """

    def test_many_long_failures_still_produce_a_bounded_note(self):
        from protean.utils.telemetry import _DESCRIBE_MAX_LENGTH

        failures = [ValueError("z" * 300) for _ in range(60)]
        interrupt = KeyboardInterrupt("stop")

        _carry_discarded_failures(
            OneSiblingFails, Placed(order_id="1"), failures, interrupt
        )

        note = interrupt.__notes__[0]
        assert len(note) <= _DESCRIBE_MAX_LENGTH + 20
        assert "<truncated>" in note
        assert "OneSiblingFails" in note


class _RaisingFilter(logging.Filter):
    def filter(self, record):
        raise RuntimeError("filter broke")


class TestCarryingFailuresWhenReportingFails:
    def test_a_note_that_cannot_be_added_is_logged(self, caplog):
        interrupt = KeyboardInterrupt("stop")
        interrupt.__notes__ = "not a list"

        with caplog.at_level(logging.DEBUG, logger="protean.utils.mixins"):
            _carry_discarded_failures(
                OneSiblingFails, Placed(order_id="1"), [ValueError("x")], interrupt
            )

        assert interrupt.__notes__ == "not a list"
        assert any(
            record.getMessage().startswith("Could not note the discarded failures")
            for record in caplog.records
        )

    def test_a_log_call_that_fails_is_reported_on_stderr(self, capsys):
        handler_logger = logging.getLogger("protean.utils.mixins")
        broken = _RaisingFilter()
        handler_logger.addFilter(broken)
        try:
            _carry_discarded_failures(
                OneSiblingFails,
                Placed(order_id="1"),
                [ValueError("x")],
                KeyboardInterrupt("stop"),
            )
        finally:
            handler_logger.removeFilter(broken)

        assert capsys.readouterr().err == (
            "Warning: could not log 1 discarded handler failures: "
            "RuntimeError: filter broke\n"
        )

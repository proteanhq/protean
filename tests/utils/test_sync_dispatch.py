# Synchronous dispatch runs breadth-first. An architecture decision record
# (ADR-0053) records this order.

import logging

import pytest

from protean import Aggregate, Event
from protean.exceptions import ExpectedVersionError
from protean.fields import String
from protean.utils.eventing import DomainMeta, Message, MessageHeaders, Metadata
from protean.utils.globals import g
from protean.utils.sync_dispatch import (
    _carry_discarded_failures,
    dispatch_events_sync,
    drain_sync_dispatch,
    enqueue_sync_dispatch,
)


class Clock(Aggregate):
    label: String()


class Ticked(Event):
    name: String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Clock)
    test_domain.register(Ticked, part_of=Clock)
    test_domain.init(traverse=False)


def _tick(name: str) -> Ticked:
    return Ticked(name=name)


def test_drain_processes_enqueued_pairs_in_fifo_order(test_domain):
    with test_domain.domain_context():
        seen = []

        class Handler:
            @classmethod
            def _handle(cls, event):
                seen.append(event.name)

        enqueue_sync_dispatch(_tick("a"), Handler)
        enqueue_sync_dispatch(_tick("b"), Handler)
        drain_sync_dispatch()

        assert seen == ["a", "b"]
        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


def test_nested_drain_is_a_noop_outer_drain_runs_everything(test_domain):
    with test_domain.domain_context():
        order = []

        class Inner:
            @classmethod
            def _handle(cls, event):
                order.append(("inner", event.name))

        class Outer:
            @classmethod
            def _handle(cls, event):
                order.append(("outer-start", event.name))
                enqueue_sync_dispatch(_tick("nested"), Inner)
                drain_sync_dispatch()
                order.append(("outer-end", event.name))

        enqueue_sync_dispatch(_tick("first"), Outer)
        drain_sync_dispatch()

        # Dispatch is breadth-first, so ``Inner`` runs after ``Outer`` returns.
        assert order == [
            ("outer-start", "first"),
            ("outer-end", "first"),
            ("inner", "nested"),
        ]


def test_each_handler_runs_with_its_event_as_the_message_in_context(test_domain):
    with test_domain.domain_context():
        root = Message.from_domain_object(_tick("root"))
        g.message_in_context = root
        seen = []

        class Handler:
            @classmethod
            def _handle(cls, event):
                seen.append((event.name, g.get("message_in_context")))

        first, second = _tick("first"), _tick("second")
        enqueue_sync_dispatch(first, Handler)
        enqueue_sync_dispatch(second, Handler)
        drain_sync_dispatch()

        assert len(seen) == 2
        for (name, message), event in zip(seen, (first, second), strict=True):
            assert name == event.name
            assert isinstance(message, Message)
            assert message.metadata.headers.type == Ticked.__type__
            assert message.data == event.payload
        assert g.get("message_in_context") is root


def test_message_in_context_restored_after_handler_error(test_domain):
    with test_domain.domain_context():
        root = Message.from_domain_object(_tick("root"))
        g.message_in_context = root
        during = []

        class Boom:
            @classmethod
            def _handle(cls, event):
                during.append(g.get("message_in_context"))
                raise RuntimeError("boom")

        enqueue_sync_dispatch(_tick("e"), Boom)
        with pytest.raises(RuntimeError, match="boom"):
            drain_sync_dispatch()

        assert len(during) == 1
        assert isinstance(during[0], Message)
        assert g.get("message_in_context") is root


def test_a_nested_event_runs_under_its_own_message(test_domain):
    with test_domain.domain_context():
        root = Message.from_domain_object(_tick("root"))
        g.message_in_context = root
        seen = []

        class Inner:
            @classmethod
            def _handle(cls, event):
                seen.append((event.name, g.get("message_in_context").data["name"]))

        class Outer:
            @classmethod
            def _handle(cls, event):
                seen.append((event.name, g.get("message_in_context").data["name"]))
                enqueue_sync_dispatch(_tick("nested"), Inner)
                drain_sync_dispatch()

        enqueue_sync_dispatch(_tick("first"), Outer)
        drain_sync_dispatch()

        assert seen == [("first", "first"), ("nested", "nested")]
        assert g.get("message_in_context") is root


def test_queue_and_flag_cleared_after_error(test_domain):
    with test_domain.domain_context():

        class Boom:
            @classmethod
            def _handle(cls, event):
                raise RuntimeError("boom")

        enqueue_sync_dispatch(_tick("x"), Boom)
        with pytest.raises(RuntimeError, match="boom"):
            drain_sync_dispatch()

        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


def test_dispatch_events_sync_queues_every_pair_then_drains_once(test_domain):
    with test_domain.domain_context():
        seen = []

        class H1:
            @classmethod
            def _handle(cls, event):
                seen.append(("h1", event.name))

        class H2:
            @classmethod
            def _handle(cls, event):
                seen.append(("h2", event.name))

        handlers = {"a": [H1, H2], "b": [H1]}

        def handlers_for(event):
            seen.append(("resolve", event.name))
            return handlers[event.name]

        dispatch_events_sync([_tick("a"), _tick("b")], handlers_for)

        # Pairs run event by event, and in handler order within an event.
        assert seen == [
            ("resolve", "a"),
            ("resolve", "b"),
            ("h1", "a"),
            ("h2", "a"),
            ("h1", "b"),
        ]
        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


def test_an_absent_outer_context_is_removed_again_after_the_drain(test_domain):
    # With no message in context before the drain, the drain removes the key
    # afterwards, as the command processor and the engine do. A later ``x in g``
    # check would treat a key set to ``None`` as a real, empty context.
    with test_domain.domain_context():
        g.pop("message_in_context", None)
        during = []

        class Handler:
            @classmethod
            def _handle(cls, event):
                during.append(g.get("message_in_context"))

        enqueue_sync_dispatch(_tick("e"), Handler)
        drain_sync_dispatch()

        assert len(during) == 1
        assert isinstance(during[0], Message)
        assert "message_in_context" not in g


# Each (event, handler class) pair is an independent reaction, as an
# architecture decision record (ADR-0031) states. A failing class does not stop
# the drain. It does not discard the classes queued behind it either. Async
# processing gives the same guarantee.


def test_a_failing_class_no_longer_skips_the_classes_behind_it(test_domain):
    with test_domain.domain_context():
        ran = []

        class A:
            @classmethod
            def _handle(cls, event):
                ran.append("A")
                raise RuntimeError("A boom")

        class B:
            @classmethod
            def _handle(cls, event):
                ran.append("B")

        class C:
            @classmethod
            def _handle(cls, event):
                ran.append("C")
                raise ValueError("C boom")

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), B)
        enqueue_sync_dispatch(_tick("e"), C)
        with pytest.raises(ExceptionGroup) as exc_info:
            drain_sync_dispatch()

        assert ran == ["A", "B", "C"]
        members = [type(e).__name__ for e in exc_info.value.exceptions]
        assert members == ["RuntimeError", "ValueError"]
        # An operator reads this message, so the test pins its exact text.
        assert (
            exc_info.value.message == "Synchronous dispatch: 2 handler classes failed"
        )
        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


def test_a_single_class_failure_keeps_its_own_type(test_domain):
    with test_domain.domain_context():
        ran = []

        class Solo:
            @classmethod
            def _handle(cls, event):
                ran.append("solo")
                raise KeyError("solo")

        class Fine:
            @classmethod
            def _handle(cls, event):
                ran.append("fine")

        enqueue_sync_dispatch(_tick("e"), Solo)
        enqueue_sync_dispatch(_tick("e"), Fine)
        with pytest.raises(KeyError, match="solo"):
            drain_sync_dispatch()

        assert ran == ["solo", "fine"]


def test_expected_version_error_is_collected_like_any_failure(test_domain, caplog):
    # The enclosing commit has already saved its writes when the drain runs. The
    # drain therefore collects a conflict with the other failures. Every class
    # behind the conflict still runs.
    with test_domain.domain_context():
        ran = []

        class A:
            @classmethod
            def _handle(cls, event):
                ran.append("A")
                raise RuntimeError("A boom")

        class Conflict:
            @classmethod
            def _handle(cls, event):
                ran.append("Conflict")
                raise ExpectedVersionError("stale")

        class After:
            @classmethod
            def _handle(cls, event):
                ran.append("After")

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), Conflict)
        enqueue_sync_dispatch(_tick("e"), After)
        with caplog.at_level(logging.ERROR):
            with pytest.raises(ExceptionGroup) as exc_info:
                drain_sync_dispatch()

        assert ran == ["A", "Conflict", "After"]
        members = exc_info.value.exceptions
        assert [type(e) for e in members] == [RuntimeError, ExpectedVersionError]
        assert str(members[1]) == "stale"
        # The drain discarded nothing, so it adds no note and writes no discard log.
        assert getattr(members[1], "__notes__", []) == []
        assert "sync_dispatch.sibling_failures_discarded" not in caplog.text
        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


def test_a_lone_expected_version_error_keeps_its_own_type(test_domain):
    with test_domain.domain_context():
        ran = []

        class Conflict:
            @classmethod
            def _handle(cls, event):
                ran.append("Conflict")
                raise ExpectedVersionError("stale")

        class After:
            @classmethod
            def _handle(cls, event):
                ran.append("After")

        enqueue_sync_dispatch(_tick("e"), Conflict)
        enqueue_sync_dispatch(_tick("e"), After)
        with pytest.raises(ExpectedVersionError, match="stale") as exc_info:
            drain_sync_dispatch()

        assert ran == ["Conflict", "After"]
        assert getattr(exc_info.value, "__notes__", []) == []


def test_base_exception_ends_the_drain_at_once(test_domain, caplog):
    # The drain never collects an interrupt, so no code swallows it. The
    # interrupt carries the failures collected before it.
    with test_domain.domain_context():
        ran = []

        class A:
            @classmethod
            def _handle(cls, event):
                ran.append("A")
                raise RuntimeError("A boom")

        class Interrupt:
            @classmethod
            def _handle(cls, event):
                ran.append("Interrupt")
                raise KeyboardInterrupt

        class Never:
            @classmethod
            def _handle(cls, event):
                ran.append("Never")

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), Interrupt)
        enqueue_sync_dispatch(_tick("e"), Never)
        with (
            caplog.at_level(logging.ERROR, logger="protean.utils.sync_dispatch"),
            pytest.raises(KeyboardInterrupt) as exc_info,
        ):
            drain_sync_dispatch()

        assert ran == ["A", "Interrupt"]
        discarded = [
            r
            for r in caplog.records
            if r.getMessage().startswith("sync_dispatch.sibling_failures_discarded")
        ]
        assert len(discarded) == 1
        assert discarded[0].levelno == logging.ERROR
        notes = getattr(exc_info.value, "__notes__", [])
        assert any("RuntimeError" in note for note in notes)
        assert getattr(g, "_sync_dispatch_queue", None) is None
        assert getattr(g, "_sync_dispatch_draining", False) is False


class _Interrupt(KeyboardInterrupt):
    pass


def test_a_discarded_failure_with_a_broken_str_does_not_break_the_drain(test_domain):
    # ``describe_exception`` renders the broken failure as ``<unprintable>``, so
    # this test reaches the note path without the guard around ``add_note``. The
    # next test covers that guard.
    with test_domain.domain_context():

        class Nasty(Exception):
            def __str__(self):
                raise RuntimeError("cannot render me")

        class A:
            @classmethod
            def _handle(cls, event):
                raise Nasty()

        class Stop:
            @classmethod
            def _handle(cls, event):
                raise _Interrupt("stop")

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), Stop)
        with pytest.raises(_Interrupt, match="stop") as exc_info:
            drain_sync_dispatch()

        notes = getattr(exc_info.value, "__notes__", [])
        assert any("<unprintable>" in note for note in notes)


def test_a_failing_add_note_does_not_replace_the_propagating_exception(test_domain):
    # The drain adds the note on a best-effort basis. When ``add_note`` raises,
    # the guard logs the error at debug level. Without the guard, the
    # ``TypeError`` would replace the interrupt, and the interrupt would be lost.
    with test_domain.domain_context():

        class A:
            @classmethod
            def _handle(cls, event):
                raise RuntimeError("A boom")

        class Stop:
            @classmethod
            def _handle(cls, event):
                exc = _Interrupt("stop")
                # A ``__notes__`` that is not a list makes ``add_note`` raise
                # ``TypeError``.
                exc.__notes__ = "not a list"
                raise exc

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), Stop)
        with pytest.raises(_Interrupt, match="stop"):
            drain_sync_dispatch()


def test_reactions_enqueued_by_a_committed_class_still_drain_after_a_sibling_fails(
    test_domain,
):
    with test_domain.domain_context():
        ran = []

        class Downstream:
            @classmethod
            def _handle(cls, event):
                ran.append(("downstream", event.name))

        class Succeeds:
            @classmethod
            def _handle(cls, event):
                ran.append(("succeeds", event.name))
                enqueue_sync_dispatch(_tick("nested"), Downstream)
                # This nested drain does nothing. The outer drain runs
                # ``Downstream``.
                drain_sync_dispatch()

        class Fails:
            @classmethod
            def _handle(cls, event):
                ran.append(("fails", event.name))
                raise RuntimeError("boom")

        enqueue_sync_dispatch(_tick("first"), Succeeds)
        enqueue_sync_dispatch(_tick("first"), Fails)
        with pytest.raises(RuntimeError, match="boom"):
            drain_sync_dispatch()

        assert ran == [
            ("succeeds", "first"),
            ("fails", "first"),
            ("downstream", "nested"),
        ]


def test_a_failing_class_that_enqueued_a_reaction_still_lets_it_drain(test_domain):
    # This test reverses
    # ``test_reactions_enqueued_by_a_committed_class_still_drain_after_a_sibling_fails``.
    # Here the class enqueues a reaction and then raises.
    with test_domain.domain_context():
        ran = []

        class Downstream:
            @classmethod
            def _handle(cls, event):
                ran.append(("downstream", event.name))

        class FailsAfterEnqueue:
            @classmethod
            def _handle(cls, event):
                ran.append(("fails", event.name))
                enqueue_sync_dispatch(_tick("nested"), Downstream)
                # This nested drain does nothing. The outer drain runs
                # ``Downstream``.
                drain_sync_dispatch()
                raise RuntimeError("boom")

        enqueue_sync_dispatch(_tick("first"), FailsAfterEnqueue)
        with pytest.raises(RuntimeError, match="boom"):
            drain_sync_dispatch()

        assert ran == [("fails", "first"), ("downstream", "nested")]


def test_a_multi_method_class_contributes_a_nested_sub_group(test_domain):
    # The drain collects a class's own ``ExceptionGroup`` as one member, so the
    # result nests one level deep. ``except*`` reaches the nested members. A
    # one-level walk of ``.exceptions`` stops at the sub-group.
    with test_domain.domain_context():

        class MultiMethod:
            @classmethod
            def _handle(cls, event):
                raise ExceptionGroup(
                    "two methods failed", [KeyError("m1"), IndexError("m2")]
                )

        class Other:
            @classmethod
            def _handle(cls, event):
                raise ValueError("other")

        enqueue_sync_dispatch(_tick("e"), MultiMethod)
        enqueue_sync_dispatch(_tick("e"), Other)
        with pytest.raises(ExceptionGroup) as exc_info:
            drain_sync_dispatch()

        outer = exc_info.value
        assert [type(m).__name__ for m in outer.exceptions] == [
            "ExceptionGroup",
            "ValueError",
        ]
        assert isinstance(outer.exceptions[0], ExceptionGroup)
        assert [type(m).__name__ for m in outer.exceptions[0].exceptions] == [
            "KeyError",
            "IndexError",
        ]


def test_failures_across_different_events_collect_into_one_group(test_domain):
    with test_domain.domain_context():

        class AFails:
            @classmethod
            def _handle(cls, event):
                raise RuntimeError(f"A:{event.name}")

        class BFails:
            @classmethod
            def _handle(cls, event):
                raise ValueError(f"B:{event.name}")

        enqueue_sync_dispatch(_tick("e1"), AFails)
        enqueue_sync_dispatch(_tick("e2"), BFails)
        with pytest.raises(ExceptionGroup) as exc_info:
            drain_sync_dispatch()

        assert [type(m).__name__ for m in exc_info.value.exceptions] == [
            "RuntimeError",
            "ValueError",
        ]


def test_no_discarded_log_on_the_normal_group_path(test_domain, caplog):
    # The drain writes the discard log only when an uncollected exception ends
    # the drain early. On this path the group carries every collected
    # failure, so the drain discarded nothing.
    with test_domain.domain_context():

        class A:
            @classmethod
            def _handle(cls, event):
                raise RuntimeError("A boom")

        class B:
            @classmethod
            def _handle(cls, event):
                raise ValueError("B boom")

        enqueue_sync_dispatch(_tick("e"), A)
        enqueue_sync_dispatch(_tick("e"), B)
        # The capture starts at DEBUG, so the check also fails when a regression
        # writes the discard record below ERROR.
        with caplog.at_level(logging.DEBUG):
            with pytest.raises(ExceptionGroup):
                drain_sync_dispatch()

        assert "sync_dispatch.sibling_failures_discarded" not in caplog.text


class _RaisingFilter(logging.Filter):
    def filter(self, record):
        raise RuntimeError("filter broke")


def test_a_note_that_cannot_be_added_is_logged(caplog):
    interrupt = KeyboardInterrupt("stop")
    interrupt.__notes__ = "not a list"

    with caplog.at_level(logging.DEBUG, logger="protean.utils.sync_dispatch"):
        _carry_discarded_failures([ValueError("x")], interrupt)

    assert interrupt.__notes__ == "not a list"
    assert any(
        record.getMessage().startswith("Could not note the discarded failures")
        for record in caplog.records
    )


def test_a_log_call_that_fails_is_reported_on_stderr(capsys):
    dispatch_logger = logging.getLogger("protean.utils.sync_dispatch")
    broken = _RaisingFilter()
    dispatch_logger.addFilter(broken)
    try:
        _carry_discarded_failures([ValueError("x")], KeyboardInterrupt("stop"))
    finally:
        dispatch_logger.removeFilter(broken)

    assert capsys.readouterr().err == (
        "Warning: could not log 1 discarded handler failures: "
        "RuntimeError: filter broke\n"
    )


class BellRang(Event):
    """An event that another domain owns, so it has no ``part_of``."""

    name: String()


def _bell_rang(test_domain) -> BellRang:
    test_domain.register_external_event(BellRang, "Belfry.BellRang.v1")
    return BellRang._rebuild_from_values(
        name="noon",
        _metadata=Metadata(
            headers=MessageHeaders(id="bell-1", type="Belfry.BellRang.v1"),
            domain=DomainMeta(
                kind="EVENT", correlation_id="corr-1", causation_id="cause-1"
            ),
        ),
    )


def test_an_external_event_runs_under_a_message_with_its_own_ids(test_domain):
    with test_domain.domain_context():
        g.message_in_context = Message.from_domain_object(_tick("root"))
        event = _bell_rang(test_domain)
        seen = []

        class Handler:
            @classmethod
            def _handle(cls, event):
                seen.append(g.get("message_in_context"))

        dispatch_events_sync([event], lambda _event: [Handler])

        assert len(seen) == 1
        message = seen[0]
        assert message.metadata.headers.id == "bell-1"
        assert message.metadata.domain.correlation_id == "corr-1"
        assert message.metadata.domain.causation_id == "cause-1"
        assert message.data == event.payload


def test_a_handler_change_to_an_external_event_message_stays_with_that_handler(
    test_domain,
):
    with test_domain.domain_context():
        event = _bell_rang(test_domain)
        seen = []

        class Writer:
            @classmethod
            def _handle(cls, event):
                message = g.message_in_context
                message.metadata = message.metadata.replace(
                    extensions={"written": True}
                )

        class Reader:
            @classmethod
            def _handle(cls, event):
                seen.append(dict(g.message_in_context.metadata.extensions))

        dispatch_events_sync([event], lambda _event: [Writer, Reader])

        assert seen == [{}]
        assert "written" not in event._metadata.extensions

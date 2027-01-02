"""Trace validation for the transactional outbox, in the layout of the OCC trace tests.

The tests cover the recorder in ``protean.utils.outbox_trace``, the
instrumentation on ``OutboxProcessor``, and the converter in
``specs/outbox_trace.py``. A process-wide ``capture()`` turns the recorder on.

``check.sh`` is the machine oracle. It accepts a real trace, rejects the
divergence fixture on conformance and rejects the no-redelivery fixture on
coverage. These tests check the Python functions that ``check.sh`` calls.
``check.sh`` runs the converter on the happy path only, so its reject branches
are tested here.
"""

import dataclasses
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from protean.core.unit_of_work import UnitOfWork
from protean.server import Engine
from protean.server.outbox_processor import OutboxProcessor
from protean.utils import outbox_trace
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox, OutboxStatus
from tests.shared import FrozenClock


@pytest.mark.no_test_domain
def test_inactive_by_default():
    assert outbox_trace.is_active() is False


@pytest.mark.no_test_domain
def test_record_is_a_noop_when_inactive():
    outbox_trace.record(action="claim", worker="w1", message="m1")
    assert outbox_trace.is_active() is False


@pytest.mark.no_test_domain
def test_capture_activates_collects_and_restores():
    assert outbox_trace.is_active() is False
    with outbox_trace.capture() as events:
        assert outbox_trace.is_active() is True
        outbox_trace.record(action="claim", worker="w1", message="m1")
        outbox_trace.record(action="publish", worker="w1", message="m1", outcome="ok")
        outbox_trace.record(
            action="mark", worker="w1", message="m1", outcome="published"
        )
    assert outbox_trace.is_active() is False
    assert events == [
        {"action": "claim", "worker": "w1", "message": "m1", "outcome": None},
        {"action": "publish", "worker": "w1", "message": "m1", "outcome": "ok"},
        {"action": "mark", "worker": "w1", "message": "m1", "outcome": "published"},
    ]


@pytest.mark.no_test_domain
def test_capture_restores_even_on_error():
    with pytest.raises(RuntimeError):
        with outbox_trace.capture():
            assert outbox_trace.is_active() is True
            raise RuntimeError("boom")
    assert outbox_trace.is_active() is False


@pytest.mark.no_test_domain
def test_nested_captures_do_not_leak():
    with outbox_trace.capture() as outer:
        outbox_trace.record(action="claim", worker="w1", message="m1")
        with outbox_trace.capture() as inner:
            outbox_trace.record(action="claim", worker="w2", message="m2")
        assert [e["worker"] for e in inner] == ["w2"]
        assert outbox_trace.is_active() is True
        outbox_trace.record(action="crash", worker="w1", message="m1")
    assert [e["action"] for e in outer] == ["claim", "crash"]
    assert outbox_trace.is_active() is False


class _CaptureEndsOnAcquire:
    """Stand in for the recorder's lock and end the capture on acquire.

    This reproduces a ``capture()`` exit that races ``record()``.
    """

    def __enter__(self) -> None:
        outbox_trace._events = None

    def __exit__(self, *exc_info: object) -> None:
        return None


@pytest.mark.no_test_domain
def test_record_drops_the_event_when_the_capture_ends_before_the_lock(monkeypatch):
    log: list = []
    monkeypatch.setattr(outbox_trace, "_events", log)
    monkeypatch.setattr(outbox_trace, "_lock", _CaptureEndsOnAcquire())

    outbox_trace.record(action="claim", worker="w1", message="m1")

    assert log == []
    assert outbox_trace.is_active() is False


_FROZEN = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def outbox_domain(test_domain):
    """Enable the outbox and freeze the clock so that lock expiry is deterministic."""
    test_domain.config["outbox"]["enabled"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"
    test_domain.init(traverse=False)
    test_domain.clock = FrozenClock(_FROZEN)
    return test_domain


def _persist_row(domain, message_id: str = "m1", stream: str = "test-stream") -> str:
    """Persist one PENDING outbox row and return its surrogate id."""
    repo = domain._get_outbox_repo("default")
    metadata = Metadata(
        headers=MessageHeaders(id=message_id, type="DummyEvent", stream=stream),
        domain=DomainMeta(stream_category=stream),
    )
    with UnitOfWork():
        repo.add(
            Outbox.create_message(
                message_id=message_id,
                stream_name=stream,
                message_type="DummyEvent",
                data={"value": 1},
                metadata=metadata,
            )
        )
    return str(repo.find_by_message_id(message_id).id)


def _make_processor(domain, worker_id: str) -> OutboxProcessor:
    engine = Engine(domain=domain, test_mode=False)
    return OutboxProcessor(
        engine=engine,
        database_provider_name="default",
        broker_provider_name="default",
        worker_id=worker_id,
    )


@pytest.mark.asyncio
async def test_success_emits_claim_publish_mark_in_order(outbox_domain):
    """The events match the spec's Claim, Publish and MarkPublished actions."""
    row_id = _persist_row(outbox_domain)
    processor = _make_processor(outbox_domain, "w1")
    await processor.initialize()

    with outbox_trace.capture() as events:
        batch = await processor.get_next_batch_of_messages()
        await processor.process_batch(batch)

    assert [e["action"] for e in events] == ["claim", "publish", "mark"]
    assert all(e["message"] == row_id for e in events)
    assert all(e["worker"] == "w1" for e in events)
    assert events[1]["outcome"] == "ok"
    assert events[2]["outcome"] == OutboxStatus.PUBLISHED.value


@pytest.mark.asyncio
async def test_publish_failure_emits_fail_and_mark_failed(outbox_domain):
    """The events match the spec's Publish fail branch and its MarkFailed action."""
    _persist_row(outbox_domain)
    processor = _make_processor(outbox_domain, "w1")
    await processor.initialize()

    with patch.object(processor.broker, "publish", side_effect=Exception("boom")):
        with outbox_trace.capture() as events:
            batch = await processor.get_next_batch_of_messages()
            await processor.process_batch(batch)

    assert [e["action"] for e in events] == ["claim", "publish", "mark"]
    assert events[1]["outcome"] == "fail"
    assert events[2]["outcome"] == OutboxStatus.FAILED.value


@pytest.mark.asyncio
async def test_publish_failure_at_last_retry_emits_mark_abandoned(outbox_domain):
    """The processor's abandoned status matches the ``abandoned`` mark the converter accepts.

    Of the processor tests here, only this one emits the abandoned mark.
    """
    _persist_row(outbox_domain)
    processor = _make_processor(outbox_domain, "w1")
    await processor.initialize()
    # The first failure sets retry_count to 1. The processor abandons a row once
    # retry_count is not below max_attempts.
    processor.retry_policy = dataclasses.replace(processor.retry_policy, max_attempts=1)

    with patch.object(processor.broker, "publish", side_effect=Exception("boom")):
        with outbox_trace.capture() as events:
            batch = await processor.get_next_batch_of_messages()
            await processor.process_batch(batch)

    assert [e["action"] for e in events] == ["claim", "publish", "mark"]
    assert events[1]["outcome"] == "fail"
    assert events[2]["outcome"] == OutboxStatus.ABANDONED.value


@pytest.mark.asyncio
async def test_claim_alone_emits_only_claim(outbox_domain):
    _persist_row(outbox_domain)
    processor = _make_processor(outbox_domain, "w1")
    await processor.initialize()

    with outbox_trace.capture() as events:
        await processor.get_next_batch_of_messages()

    assert [e["action"] for e in events] == ["claim"]
    assert not any(e["action"] in ("publish", "mark") for e in events)


@pytest.mark.asyncio
async def test_processing_outside_a_capture_records_nothing(outbox_domain):
    _persist_row(outbox_domain)
    processor = _make_processor(outbox_domain, "w1")
    await processor.initialize()

    batch = await processor.get_next_batch_of_messages()
    successful = await processor.process_batch(batch)

    assert successful == 1
    assert outbox_trace.is_active() is False


@pytest.mark.asyncio
async def test_crash_redelivery_republishes_the_reclaimed_row(outbox_domain):
    """The second worker's publish is the at-least-once duplicate the coverage check witnesses."""
    row_id = _persist_row(outbox_domain)
    worker1 = _make_processor(outbox_domain, "w1")
    worker2 = _make_processor(outbox_domain, "w2")
    await worker1.initialize()
    await worker2.initialize()

    with outbox_trace.capture() as events:
        batch = await worker1.get_next_batch_of_messages()
        success, _ = await worker1._publish_message(batch[0])
        assert success is True

        # The worker crashes before the mark, so the row stays PROCESSING under a
        # live lock.
        outbox_trace.record(action="crash", worker="w1", message=row_id)

        # The lock lapses once the clock passes locked_until.
        outbox_domain.clock.advance(timedelta(minutes=10))
        outbox_trace.record(action="lock_expire", worker="w1", message=row_id)

        batch2 = await worker2.get_next_batch_of_messages()
        assert len(batch2) == 1
        await worker2.process_batch(batch2)

    assert [e["action"] for e in events] == [
        "claim",
        "publish",
        "crash",
        "lock_expire",
        "claim",
        "publish",
        "mark",
    ]
    publishes = [e for e in events if e["action"] == "publish"]
    assert len(publishes) == 2
    assert all(e["message"] == row_id and e["outcome"] == "ok" for e in publishes)
    claims = [e for e in events if e["action"] == "claim"]
    assert [e["worker"] for e in claims] == ["w1", "w2"]
    assert events[-1] == {
        "action": "mark",
        "worker": "w2",
        "message": row_id,
        "outcome": OutboxStatus.PUBLISHED.value,
    }


_SPEC = Path(__file__).resolve().parents[2] / "specs" / "outbox_trace.py"
_module_spec = importlib.util.spec_from_file_location("specs_outbox_trace", _SPEC)
outbox_trace_script = importlib.util.module_from_spec(_module_spec)
_module_spec.loader.exec_module(outbox_trace_script)


def _write(path: Path, events: list[dict]) -> Path:
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def _redelivery_log() -> list[dict]:
    return [
        {"action": "claim", "worker": "wa", "message": "ma", "outcome": None},
        {"action": "publish", "worker": "wa", "message": "ma", "outcome": "ok"},
        {"action": "crash", "worker": "wa", "message": "ma", "outcome": None},
        {"action": "lock_expire", "worker": "wa", "message": "ma", "outcome": None},
        {"action": "claim", "worker": "wb", "message": "ma", "outcome": None},
        {"action": "publish", "worker": "wb", "message": "ma", "outcome": "ok"},
        {"action": "mark", "worker": "wb", "message": "ma", "outcome": "published"},
    ]


@pytest.mark.no_test_domain
def test_valid_log_converts_to_a_runnable_module(tmp_path):
    # Two workers and one message give WorkersDef == 1..2 and MessagesDef == 1..1.
    # The log holds one crash. MaxCrashesDef == 1 shows that the converter counts
    # crashes from the log.
    log = _write(tmp_path / "log.jsonl", _redelivery_log())
    out = tmp_path / "OutboxTrace_run.tla"

    assert outbox_trace_script._to_tla(log, out) == 0

    text = out.read_text(encoding="utf-8")
    assert "---- MODULE OutboxTrace_run ----" in text
    assert "EXTENDS OutboxTrace" in text
    assert 'action |-> "publish", worker |-> 1, msg |-> 1, outcome |-> "ok"' in text
    assert 'action |-> "claim", worker |-> 2, msg |-> 1, outcome |-> "none"' in text
    assert "MessagesDef == 1..1" in text
    assert "WorkersDef == 1..2" in text
    assert "MaxCrashesDef == 1" in text
    # The log has no failing marks, so MaxRetriesDef takes its floor of 1.
    assert "MaxRetriesDef == 1" in text


@pytest.mark.no_test_domain
def test_failing_marks_raise_the_retry_bound(tmp_path):
    # A message reaches ABANDONED when its failing-mark count hits MaxRetries.
    # This message fails once and is then abandoned. Its two failing marks set the
    # bound to 2.
    log = _write(
        tmp_path / "fail.jsonl",
        [
            {"action": "claim", "worker": "w", "message": "m", "outcome": None},
            {"action": "publish", "worker": "w", "message": "m", "outcome": "fail"},
            {"action": "mark", "worker": "w", "message": "m", "outcome": "failed"},
            {"action": "publish", "worker": "w", "message": "m", "outcome": "fail"},
            {"action": "mark", "worker": "w", "message": "m", "outcome": "abandoned"},
        ],
    )
    out = tmp_path / "o.tla"
    assert outbox_trace_script._to_tla(log, out) == 0
    text = out.read_text(encoding="utf-8")
    assert "MaxRetriesDef == 2" in text
    assert 'outcome |-> "abandoned"' in text


@pytest.mark.no_test_domain
def test_empty_log_is_rejected(tmp_path):
    log = _write(tmp_path / "empty.jsonl", [])
    assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2


@pytest.mark.no_test_domain
def test_unknown_action_is_rejected(tmp_path):
    log = _write(
        tmp_path / "bad.jsonl",
        [{"action": "teleport", "worker": "w", "message": "m"}],
    )
    assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2


@pytest.mark.no_test_domain
def test_missing_required_field_is_rejected(tmp_path):
    # The converter returns the reject status for a missing "message" and raises
    # no KeyError.
    log = _write(tmp_path / "missing.jsonl", [{"action": "claim", "worker": "w"}])
    assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2


@pytest.mark.no_test_domain
def test_non_string_id_is_rejected(tmp_path):
    # The converter maps ids by identity, so each id must be a string. Rejecting
    # an int keeps 5 and "5" from colliding.
    for bad in (5, [1], {"a": 1}, True, 1.5, None):
        log = _write(
            tmp_path / "id.jsonl",
            [{"action": "claim", "worker": bad, "message": "m"}],
        )
        assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2, bad


@pytest.mark.no_test_domain
def test_publish_without_valid_outcome_is_rejected(tmp_path):
    # The model reads a publish outcome to pin the broker-receive branch, so a publish
    # without ok/fail is malformed.
    for outcome in (None, "maybe", "published"):
        log = _write(
            tmp_path / "pub.jsonl",
            [{"action": "publish", "worker": "w", "message": "m", "outcome": outcome}],
        )
        assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2, outcome


@pytest.mark.no_test_domain
def test_mark_without_valid_outcome_is_rejected(tmp_path):
    # The model reads a mark outcome to pin the terminal status, so a mark without a
    # valid status is malformed.
    for outcome in (None, "ok", "done"):
        log = _write(
            tmp_path / "mark.jsonl",
            [{"action": "mark", "worker": "w", "message": "m", "outcome": outcome}],
        )
        assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2, outcome


@pytest.mark.no_test_domain
def test_too_many_ids_is_rejected(tmp_path):
    # The converter rejects more than MAX_IDS ids so that it never generates an
    # oversized module.
    events = [
        {"action": "claim", "worker": f"w{i}", "message": "m"}
        for i in range(outbox_trace_script.MAX_IDS + 1)
    ]
    log = _write(tmp_path / "many.jsonl", events)
    assert outbox_trace_script._to_tla(log, tmp_path / "o.tla") == 2


@pytest.mark.no_test_domain
def test_invalid_json_line_is_rejected(tmp_path):
    (tmp_path / "broken.jsonl").write_text('{"action": oops}\n', encoding="utf-8")
    assert (
        outbox_trace_script._to_tla(tmp_path / "broken.jsonl", tmp_path / "o.tla") == 2
    )


@pytest.mark.no_test_domain
def test_non_object_line_is_rejected(tmp_path):
    (tmp_path / "scalar.jsonl").write_text("42\n", encoding="utf-8")
    assert (
        outbox_trace_script._to_tla(tmp_path / "scalar.jsonl", tmp_path / "o.tla") == 2
    )


@pytest.mark.no_test_domain
def test_witnesses_redelivery_needs_a_post_crash_republish():
    """The guard keeps ``check.sh`` from passing a trace that never exercises a redelivery.

    ``check.sh`` runs the guard on the happy path only, so these cases test its
    other branches.
    """
    witnesses = outbox_trace_script._witnesses_redelivery

    # The redelivery log publishes a message, crashes, then publishes it again.
    assert witnesses(_redelivery_log())
    # No crash: a second publish of the same message is not a crash redelivery.
    assert not witnesses(
        [
            {"action": "publish", "worker": "w", "message": "m", "outcome": "ok"},
            {"action": "publish", "worker": "w", "message": "m", "outcome": "ok"},
        ]
    )
    # The republish is a failed publish: the broker did not receive it, so no witness.
    assert not witnesses(
        [
            {"action": "publish", "worker": "w", "message": "m", "outcome": "ok"},
            {"action": "crash", "worker": "w", "message": "m", "outcome": None},
            {"action": "publish", "worker": "w", "message": "m", "outcome": "fail"},
        ]
    )
    # The post-crash publish is a different, never-published message: no witness.
    assert not witnesses(
        [
            {"action": "publish", "worker": "w", "message": "m1", "outcome": "ok"},
            {"action": "crash", "worker": "w", "message": "m1", "outcome": None},
            {"action": "publish", "worker": "w", "message": "m2", "outcome": "ok"},
        ]
    )


@pytest.mark.no_test_domain
def test_converter_reads_the_recorder_schema_fields():
    # The converter reads these keys by name from each event, so a rename in
    # OutboxEvent breaks the script at run time.
    from protean.utils.outbox_trace import OutboxEvent

    assert set(OutboxEvent.__annotations__) == {
        "action",
        "worker",
        "message",
        "outcome",
    }

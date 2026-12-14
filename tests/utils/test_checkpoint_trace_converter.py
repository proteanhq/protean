# `check.sh` runs only a valid conversion and the two valid fixtures. These
# tests cover the converter's guards against malformed input. They also cover
# how the converter drops repeated commits and TLA+ stutter steps. They pin the
# `CheckpointEvent` field names that the converter reads.

import importlib.util
import json
import re
from pathlib import Path

import pytest

from protean.utils.checkpoint_trace import CheckpointEvent

pytestmark = pytest.mark.no_test_domain

# The script is standalone so that `to-tla` runs under a bare python3 without
# protean. `specs/` is not a Python package, so the test loads the script by path.
_SPEC = Path(__file__).resolve().parents[2] / "specs" / "checkpoint_trace.py"
_module_spec = importlib.util.spec_from_file_location("specs_checkpoint_trace", _SPEC)
checkpoint_trace_script = importlib.util.module_from_spec(_module_spec)
_module_spec.loader.exec_module(checkpoint_trace_script)


def _write(path: Path, events: list[dict]) -> Path:
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def _batch(cursor, present, safe, abandoned=None):
    return {
        "cursor": cursor,
        "present": present,
        "abandoned": abandoned or [],
        "safe": safe,
    }


def _reject(log, out, capsys, expected):
    """Assert that the converter rejects `log` with exit 2 and writes no module.

    Every guard exits 2. The stderr match tells the guards apart.
    """
    assert checkpoint_trace_script._to_tla(log, out) == 2
    err = capsys.readouterr().err
    assert expected in err, f"expected {expected!r} in stderr, got: {err!r}"
    assert not out.exists()


def test_valid_log_converts_to_a_runnable_module(tmp_path):
    # A real trace has this shape: a stranded gap that fills, and an abandoned hole.
    log = _write(
        tmp_path / "log.jsonl",
        [_batch(0, [1, 3], 1), _batch(1, [3], 3, abandoned=[2])],
    )
    out = tmp_path / "CheckpointTrace_run.tla"

    assert checkpoint_trace_script._to_tla(log, out) == 0

    text = out.read_text(encoding="utf-8")
    assert "---- MODULE CheckpointTrace_run ----" in text
    assert "TraceN == 3" in text
    assert 'TraceFate == [p \\in 1..3 |-> IF p \\in {1, 3} THEN "C" ELSE "R"]' in text
    # Position 3 appears in both batches and commits once.
    assert re.findall(r"\[kind \|-> [^]]*\]", text) == [
        '[kind |-> "commit", pos |-> 1]',
        '[kind |-> "commit", pos |-> 3]',
        '[kind |-> "advance", safe |-> 1]',
        '[kind |-> "abandon", pos |-> 2]',
        '[kind |-> "advance", safe |-> 3]',
    ]


def test_no_progress_tick_is_dropped(tmp_path):
    # A batch whose watermark does not pass the running cursor holds at a gap. It
    # maps to no Tick, so the converter drops its advance as a stutter.
    log = _write(
        tmp_path / "hold.jsonl",
        [_batch(0, [1, 3], 1), _batch(1, [3], 1), _batch(1, [2, 3], 3)],
    )
    out = tmp_path / "o.tla"
    assert checkpoint_trace_script._to_tla(log, out) == 0
    text = out.read_text(encoding="utf-8")
    # The middle batch holds at safe 1, equal to the running cursor, so it adds no
    # advance.
    assert text.count('kind |-> "advance"') == 2
    assert '[kind |-> "advance", safe |-> 1]' in text
    assert '[kind |-> "advance", safe |-> 3]' in text


def test_fresh_subscription_hold_at_the_0_floor_is_dropped(tmp_path):
    # A fresh subscription's first batch holds at a gap with both watermarks at 0,
    # so it adds no advance.
    log = _write(
        tmp_path / "fresh.jsonl",
        [_batch(0, [2, 3], 0), _batch(0, [1, 2, 3], 3)],
    )
    out = tmp_path / "o.tla"
    assert checkpoint_trace_script._to_tla(log, out) == 0
    text = out.read_text(encoding="utf-8")
    assert text.count('kind |-> "commit"') == 3
    assert text.count('kind |-> "advance"') == 1
    assert '[kind |-> "advance", safe |-> 3]' in text


def test_empty_log_is_rejected(tmp_path, capsys):
    log = _write(tmp_path / "empty.jsonl", [])
    _reject(log, tmp_path / "o.tla", capsys, "has no events")


def test_log_without_a_commit_is_rejected(tmp_path, capsys):
    # A batch that saw nothing present records no committed position, so the model
    # has nothing to replay.
    log = _write(tmp_path / "nocommit.jsonl", [_batch(0, [], 0)])
    _reject(log, tmp_path / "o.tla", capsys, "records no committed position")


def test_log_without_an_advance_is_rejected(tmp_path, capsys):
    # Safe equals the cursor, so the log has no Tick to replay.
    log = _write(tmp_path / "noadvance.jsonl", [_batch(0, [1], 0)])
    _reject(log, tmp_path / "o.tla", capsys, "records no cursor advance")


def test_position_committed_then_abandoned_is_rejected(tmp_path, capsys):
    # A position is visible (committed) or a rolled-back hole (abandoned), so a log
    # that claims both is malformed.
    log = _write(
        tmp_path / "both.jsonl",
        [_batch(0, [1, 2], 2), _batch(2, [3], 3, abandoned=[2])],
    )
    _reject(log, tmp_path / "o.tla", capsys, "is both committed and abandoned")


def test_position_abandoned_then_committed_is_rejected(tmp_path, capsys):
    log = _write(
        tmp_path / "both2.jsonl",
        [_batch(0, [1], 1, abandoned=[2]), _batch(1, [2, 3], 3)],
    )
    _reject(log, tmp_path / "o.tla", capsys, "is both committed and abandoned")


def test_non_contiguous_cursor_is_rejected(tmp_path, capsys):
    # The replay reproduces one monotonic cursor from 0. A spliced or crash-resume
    # log has a batch that starts away from where the previous batch ended.
    log = _write(
        tmp_path / "jump.jsonl",
        [_batch(0, [1], 1), _batch(5, [6], 6)],
    )
    _reject(log, tmp_path / "o.tla", capsys, "batch starts at cursor")


def test_watermark_above_highest_position_is_rejected(tmp_path, capsys):
    # `global_position` is 1-based, so the watermark never settles above the
    # highest recorded position. The converter rejects such a log, so TLC does not
    # abort on `0..N`.
    log = _write(tmp_path / "over.jsonl", [_batch(0, [1], 100)])
    _reject(log, tmp_path / "o.tla", capsys, "above the highest recorded position")


def test_missing_field_is_rejected(tmp_path, capsys):
    log = _write(
        tmp_path / "missing.jsonl",
        [{"cursor": 0, "present": [1], "safe": 1}],
    )
    _reject(log, tmp_path / "o.tla", capsys, "missing field(s)")


def test_non_integer_position_is_rejected(tmp_path, capsys):
    cases = [
        ({"cursor": "x", "present": [1], "abandoned": [], "safe": 1}, "cursor must be"),
        ({"cursor": 0, "present": [1], "abandoned": [], "safe": "y"}, "safe must be"),
    ]
    for i, (bad, expected) in enumerate(cases):
        log = _write(tmp_path / "nonint.jsonl", [bad])
        _reject(log, tmp_path / f"nonint_{i}.tla", capsys, expected)


def test_float_negative_and_zero_positions_are_rejected(tmp_path, capsys):
    # `present` holds 1-based positions. A 0 would put TraceFate outside the `1..N`
    # domain of Checkpoint.tla.
    for i, bad in enumerate((1.9, -1, True, 0)):
        log = _write(
            tmp_path / "nat.jsonl",
            [{"cursor": 0, "present": [bad], "abandoned": [], "safe": 1}],
        )
        _reject(log, tmp_path / f"nat_{i}.tla", capsys, "present entry must be")


def test_present_not_a_list_is_rejected(tmp_path, capsys):
    log = _write(
        tmp_path / "notlist.jsonl",
        [{"cursor": 0, "present": 1, "abandoned": [], "safe": 1}],
    )
    _reject(log, tmp_path / "o.tla", capsys, "present must be a list")


def test_non_object_line_is_rejected(tmp_path, capsys):
    (tmp_path / "scalar.jsonl").write_text("42\n", encoding="utf-8")
    _reject(tmp_path / "scalar.jsonl", tmp_path / "o.tla", capsys, "not a JSON object")


def test_invalid_json_line_is_rejected(tmp_path, capsys):
    (tmp_path / "broken.jsonl").write_text('{"cursor": oops}\n', encoding="utf-8")
    _reject(tmp_path / "broken.jsonl", tmp_path / "o.tla", capsys, "invalid JSON")


def test_converter_reads_the_recorder_schema_fields():
    # The converter reads these keys by name from each event, so a rename in
    # `CheckpointEvent` breaks the script.
    assert set(CheckpointEvent.__annotations__) == {
        "cursor",
        "present",
        "abandoned",
        "safe",
    }

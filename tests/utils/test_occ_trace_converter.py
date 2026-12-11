# ``check.sh`` runs only the successful conversion and the two valid fixtures.
# The tests in this file run the converter on malformed input.

import importlib.util
import json
from pathlib import Path

import pytest

from protean.utils.occ_trace import OCCEvent

# These tests use no domain, so they skip the autouse fixture.
pytestmark = pytest.mark.no_test_domain

# ``specs/occ_trace.py`` is a standalone script outside any package, so
# ``to-tla`` can run it under a bare python3 without protean.
_SPEC = Path(__file__).resolve().parents[2] / "specs" / "occ_trace.py"
_module_spec = importlib.util.spec_from_file_location("specs_occ_trace", _SPEC)
occ_trace_script = importlib.util.module_from_spec(_module_spec)
_module_spec.loader.exec_module(occ_trace_script)


def _write(path: Path, events: list[dict]) -> Path:
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def _committed(base, after, stream="counter:seed"):
    return {
        "stream": stream,
        "writer": "t",
        "base": base,
        "outcome": "committed",
        "version_after": after,
    }


def _conflicted(base, stream="counter:seed"):
    return {
        "stream": stream,
        "writer": "t",
        "base": base,
        "outcome": "conflicted",
        "version_after": base + 1,
    }


def test_valid_log_converts_to_a_runnable_module(tmp_path):
    log = _write(tmp_path / "log.jsonl", [_committed(0, 1), _conflicted(0)])
    out = tmp_path / "OCCTrace_run.tla"

    assert occ_trace_script._to_tla(log, out) == 0

    text = out.read_text(encoding="utf-8")
    assert "---- MODULE OCCTrace_run ----" in text
    # The converter names writers by their position in the log.
    assert 'TraceWriters == {"w1", "w2"}' in text
    assert 'outcome |-> "committed", after |-> 1' in text
    assert 'outcome |-> "conflicted"' in text


def test_empty_log_is_rejected(tmp_path):
    log = _write(tmp_path / "empty.jsonl", [])
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_multiple_streams_are_rejected(tmp_path):
    # Optimistic concurrency works per aggregate, so a trace covers one stream.
    log = _write(
        tmp_path / "multi.jsonl",
        [_committed(0, 1, stream="a:1"), _committed(0, 1, stream="b:2")],
    )
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_bad_outcome_is_rejected(tmp_path):
    log = _write(
        tmp_path / "bad.jsonl",
        [{"stream": "counter:seed", "writer": "t", "base": 0, "outcome": "maybe"}],
    )
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_committed_without_version_after_is_rejected(tmp_path):
    # The model reads ``after`` on a commit. A commit without ``after`` is
    # malformed, so the converter rejects it.
    log = _write(
        tmp_path / "noafter.jsonl",
        [
            {
                "stream": "counter:seed",
                "writer": "t",
                "base": 0,
                "outcome": "committed",
                "version_after": None,
            }
        ],
    )
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_conflict_without_version_after_falls_back_to_base(tmp_path):
    # A conflict leaves the version unchanged. The model never reads ``after``
    # for a conflict. The converter uses the base for a missing value.
    log = _write(
        tmp_path / "conf.jsonl",
        [
            _committed(0, 1),
            {
                "stream": "counter:seed",
                "writer": "t",
                "base": 0,
                "outcome": "conflicted",
                "version_after": None,
            },
        ],
    )
    out = tmp_path / "o.tla"
    assert occ_trace_script._to_tla(log, out) == 0
    assert 'outcome |-> "conflicted", after |-> 0' in out.read_text(encoding="utf-8")


def test_missing_required_field_is_rejected(tmp_path):
    # The converter returns an error code and raises no ``KeyError``.
    log = _write(
        tmp_path / "missing.jsonl",
        # Only ``stream`` is missing.
        [{"writer": "t", "base": 0, "outcome": "committed", "version_after": 1}],
    )
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_non_integer_version_is_rejected(tmp_path):
    # The converter returns an error code and raises no ``ValueError``.
    log = _write(
        tmp_path / "nonint.jsonl",
        [
            {
                "stream": "counter:seed",
                "writer": "t",
                "base": "x",
                "outcome": "conflicted",
            }
        ],
    )
    assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2


def test_float_and_negative_versions_are_rejected(tmp_path):
    # Versions are natural numbers. ``int()`` would truncate a float. The
    # converter rejects a float or a negative before TLC sees the value.
    for bad in (1.9, -1):
        log = _write(
            tmp_path / "nat.jsonl",
            [
                {
                    "stream": "counter:seed",
                    "writer": "t",
                    "base": bad,
                    "outcome": "conflicted",
                }
            ],
        )
        assert occ_trace_script._to_tla(log, tmp_path / "o.tla") == 2, bad


def test_non_object_line_is_rejected(tmp_path):
    (tmp_path / "scalar.jsonl").write_text("42\n", encoding="utf-8")
    assert occ_trace_script._to_tla(tmp_path / "scalar.jsonl", tmp_path / "o.tla") == 2


def test_invalid_json_line_is_rejected(tmp_path):
    # The converter returns an error code and raises no ``JSONDecodeError``.
    (tmp_path / "broken.jsonl").write_text('{"stream": oops}\n', encoding="utf-8")
    assert occ_trace_script._to_tla(tmp_path / "broken.jsonl", tmp_path / "o.tla") == 2


def test_converter_reads_the_recorder_schema_fields():
    # The converter reads these keys by name from each event. A rename in
    # ``OCCEvent`` has to be matched here, or the script fails at run time.
    assert set(OCCEvent.__annotations__) == {
        "stream",
        "writer",
        "base",
        "outcome",
        "version_after",
    }

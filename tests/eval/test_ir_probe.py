"""Cover the ``build_ir`` branches that ``test_gold`` and ``test_compare`` skip.

These are the branches that return ``{}``, and the stdout decoder, which returns
the IR from among a project's other prints.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.eval import ir_probe
from tests.eval.ir_probe import _decode_ir, build_ir

pytestmark = pytest.mark.no_test_domain


def test_build_ir_returns_empty_for_a_project_with_no_domain(tmp_path: Path) -> None:
    assert build_ir(tmp_path) == {}


def test_build_ir_returns_empty_for_a_domain_that_will_not_import(
    tmp_path: Path,
) -> None:
    # The CLI sends a print made during import to stderr. An ``atexit`` print
    # reaches stdout after the CLI has failed.
    (tmp_path / "domain.py").write_text(
        "import atexit\n"
        'atexit.register(print, \'{"elements": {}, "clusters": {}}\')\n'
        'raise RuntimeError("the domain will not import")\n'
    )
    assert build_ir(tmp_path) == {}


def test_build_ir_returns_empty_on_a_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The domain is valid after the sleep, so only the timeout can return {}.
    (tmp_path / "domain.py").write_text(
        "import time\n\n"
        "time.sleep(60)\n\n"
        "from protean.domain import Domain\n\n"
        'domain = Domain(name="Slow")\n'
    )
    monkeypatch.setattr(ir_probe, "_IR_TIMEOUT_SECONDS", 0.5)
    assert build_ir(tmp_path) == {}


class TestDecodeIr:
    def test_picks_the_ir_over_a_print_after_it(self) -> None:
        ir = {"elements": {"AGGREGATE": []}, "clusters": {}}
        stdout = json.dumps(ir) + "\n" + json.dumps({"debug": 1}) + "\n"
        assert _decode_ir(stdout) == ir

    def test_picks_the_ir_over_a_print_before_it(self) -> None:
        ir = {"elements": {"COMMAND": ["app.commands.PlaceOrder"]}, "clusters": {}}
        stdout = json.dumps({"log": "loading"}) + "\n" + json.dumps(ir) + "\n"
        assert _decode_ir(stdout) == ir

    def test_no_json_object_decodes_to_empty(self) -> None:
        assert _decode_ir("no json here\n") == {}
        assert _decode_ir("") == {}

    def test_falls_back_to_the_last_object_when_none_carry_elements(self) -> None:
        stdout = json.dumps({"a": 1}) + "\n" + json.dumps({"b": 2}) + "\n"
        assert _decode_ir(stdout) == {"b": 2}

"""``test_gold`` and ``test_compare`` skip the two ``build_ir`` branches covered here.

One branch is a project with no discoverable domain. The other is the stdout
decoder, which returns the IR from among a project's other prints.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.eval.ir_probe import _decode_ir, build_ir

pytestmark = pytest.mark.no_test_domain


def test_build_ir_returns_empty_for_a_project_with_no_domain(tmp_path: Path) -> None:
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

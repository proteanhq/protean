"""Check the Capability Ports table on ``docs/reference/adapters/broker/index.md``."""

import re

import pytest

from protean.port.broker import CAPABILITY_PORTS
from tests.docs.support import DOCS

pytestmark = pytest.mark.no_test_domain

_PAGE = DOCS / "reference" / "adapters" / "broker" / "index.md"

_HEADING = "### Capability Ports\n"
_HEADER = "| Flag | Sub-protocol |"
_SEPARATOR = "|------|--------------|"
_ROW = re.compile(r"^\| `(\w+)` \| `(\w+)` \|$")


def _table_lines() -> list[str]:
    text = _PAGE.read_text(encoding="utf-8")
    assert _HEADING in text, f"{_PAGE} has no '{_HEADING.strip()}' heading"
    section = text.split(_HEADING, 1)[1].split("\n#", 1)[0]
    return [line for line in section.splitlines() if line.startswith("|")]


def test_table_maps_each_flag_to_its_sub_protocol():
    lines = _table_lines()
    assert lines[:2] == [_HEADER, _SEPARATOR]

    unmatched = [line for line in lines[2:] if not _ROW.match(line)]
    assert unmatched == []
    pairs = [(row[1], row[2]) for line in lines[2:] if (row := _ROW.match(line))]
    flags = [flag for flag, _ in pairs]
    assert len(flags) == len(set(flags)), flags

    assert dict(pairs) == {
        flag.name: port.__name__ for flag, port in CAPABILITY_PORTS.items()
    }

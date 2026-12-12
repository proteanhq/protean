"""Check the Capability Ports table on ``docs/reference/adapters/broker/index.md``."""

import re

import pytest

from protean.port.broker import CAPABILITY_PORTS
from tests.docs.support import DOCS

pytestmark = pytest.mark.no_test_domain

_PAGE = DOCS / "reference" / "adapters" / "broker" / "index.md"

_ROW = re.compile(r"^\| `(\w+)` \| `(\w+)` \|$")


def _table_rows() -> dict[str, str]:
    text = _PAGE.read_text(encoding="utf-8")
    section = text.split("### Capability Ports\n", 1)[1].split("\n#", 1)[0]
    rows = [_ROW.match(line) for line in section.splitlines()]
    return {match[1]: match[2] for match in rows if match}


def test_table_maps_each_flag_to_its_sub_protocol():
    rows = _table_rows()
    assert rows

    assert rows == {flag.name: port.__name__ for flag, port in CAPABILITY_PORTS.items()}

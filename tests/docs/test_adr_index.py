"""The ADR index in ``docs/adr/README.md`` shows the status each ADR states."""

import re

import pytest

from tests.docs.support import DOCS

pytestmark = pytest.mark.no_test_domain

ADR_DIR = DOCS / "adr"
ADRS = sorted(ADR_DIR.glob("[0-9]*.md"))

_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_STATUS_LINE = re.compile(r"^\*\*Status:\*\* (.+)$", re.MULTILINE)
_STATUS = re.compile(
    r"(Proposed|Accepted|Deprecated|Superseded by ADR-\d{4})(?=\.\s|\.?$)"
)
_INDEX_ROW = re.compile(r"^\| \[\d{4}\]\(([^)]+)\) \| .+ \| (.+?) \|$", re.MULTILINE)


def _status(text: str) -> str:
    """Return the lifecycle status ``text`` opens with, without link markup."""
    match = _STATUS.match(_LINK.sub(r"\1", text))
    assert match, f"{text!r} does not open with a status from docs/adr/README.md"
    return match.group(1)


def _index_rows() -> list[tuple[str, str]]:
    """Return the file name and status cell of each index row."""
    return _INDEX_ROW.findall((ADR_DIR / "README.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", ADRS, ids=lambda path: path.name)
def test_index_row_matches_the_status_line(path):
    text = path.read_text(encoding="utf-8")
    lines = _STATUS_LINE.findall(text)

    assert "| **Status** |" not in text, "Write the status as a `**Status:**` line"
    assert len(lines) == 1, f"{path.name} needs one `**Status:** <status>` line"
    assert _status(dict(_index_rows())[path.name]) == _status(lines[0])


def test_index_lists_every_adr_once():
    assert ADRS
    assert [name for name, _ in _index_rows()] == [path.name for path in ADRS]


@pytest.mark.parametrize("text", ["Acepted", "Accepted-ish", "Superseded"])
def test_an_unknown_status_fails(text):
    with pytest.raises(AssertionError, match="does not open with a status"):
        _status(text)

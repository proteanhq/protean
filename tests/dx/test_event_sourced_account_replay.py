"""The ``Account`` example in the event-sourced-aggregate skill replays to the same state.

``Account.from_events()`` starts from a blank aggregate that holds only the
constant defaults and empty collections. The ``opened()`` handler has to set
every other field that refuses ``None``. The snippet guard in
``tests/dx/test_skill_snippets.py`` runs the blocks without comparing state.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from protean import dx
from protean.exceptions import ValidationError
from tests.dx.support import load_asset
from tests.support.snippets import extract_blocks

pytestmark = pytest.mark.no_test_domain

SKILL_FILE = (
    Path(str(dx.pack_files())) / dx.SKILLS_DIR / "event-sourced-aggregate" / "SKILL.md"
)

FULL_OPENED = """\
    @apply
    def opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner_name = event.owner_name
        self.status = "ACTIVE"
"""

STATUS_ONLY_OPENED = """\
    @apply
    def opened(self, event: AccountOpened):
        self.status = "ACTIVE"
"""


def _account_source() -> str:
    """Return the skill's runnable blocks up to and including the one that defines ``Account``."""
    sources = []
    for block in extract_blocks(SKILL_FILE.read_text(encoding="utf-8")):
        if block.fragment:
            continue
        sources.append(block.source)
        if "class Account(" in block.source:
            return "\n".join(sources)
    raise AssertionError(f"no block in {SKILL_FILE} defines `class Account`")


def _open_and_replay(source: str, tmp_path: Path):
    """Run ``source`` and return an opened account and the account rebuilt from its events."""
    # The blocks run as a module file, so the domain's init() finds their
    # classes when it traverses the module's folder.
    path = tmp_path / "account" / "domain.py"
    path.parent.mkdir()
    path.write_text(source, encoding="utf-8")
    module = load_asset(path, tmp_path)
    module.domain.init()

    with module.domain.domain_context():
        original = module.Account.open(account_id="ACC-001", owner_name="Alice")
        events = list(original._events)
        assert events, "Account.open() must raise at least one event"
        replayed = module.Account.from_events(events)
    return original, replayed


def test_replayed_account_matches_the_original(tmp_path):
    original, replayed = _open_and_replay(_account_source(), tmp_path)

    assert (original.account_id, original.owner_name, original.status) == (
        "ACC-001",
        "Alice",
        "ACTIVE",
    )
    assert replayed.account_id == original.account_id
    assert replayed.owner_name == original.owner_name
    assert replayed.status == original.status


def test_status_only_opened_handler_is_refused_at_the_first_event(tmp_path):
    source = _account_source()
    assert FULL_OPENED in source, "the skill's opened() handler no longer matches"
    broken = source.replace(FULL_OPENED, STATUS_ONLY_OPENED)
    assert broken != source

    with pytest.raises(ValidationError) as exc:
        _open_and_replay(broken, tmp_path)

    assert set(exc.value.messages) == {"account_id", "owner_name"}

"""Check the DX pack accessor (``protean.dx``) against the pack in the source tree.

The clean-venv wheel check in CI proves that the same resources survive the
build into an installed wheel.
"""

from pathlib import Path

import pytest

import protean
from protean import dx
from protean.dx import pack

# The tests read package data and never touch a Domain, so they skip the setup
# cost of the autouse test_domain fixture.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
SKILLS_ROOT = PACK_ROOT / dx.SKILLS_DIR
RULES_DIR = "rules"

# A zip install has no filesystem root, and the accessor does not promise one.
# The guards that walk the pack tree skip on a zip install. CI installs the pack
# unzipped and runs them.
requires_pack_on_disk = pytest.mark.skipif(
    not PACK_ROOT.is_dir(),
    reason="DX pack is not unpacked on disk; these guards walk the pack tree",
)

# The seed skill carries prose only, with no runnable examples and no references
# layer. Every other skill is a teaching skill that ships both. The layers
# guards name only the seed, with no hard-coded skill list. They still hold after
# a re-sync adds or prunes teaching skills.
SEED_SKILL = "protean-overview"

# The change that drops a teaching skill from the pack also removes it from this
# set. The set catches a lost skill even when a junk directory keeps the skill
# count the same. Add each new teaching skill here.
EXPECTED_TEACHING_SKILLS = frozenset(
    {
        "add-command",
        "add-domain-service-flow",
        "add-event",
        "add-field",
        "add-read-model",
        "add-saga-flow",
        "add-subscriber-flow",
        "add-use-case",
        "add-validation",
        "aggregate",
        "api-endpoint",
        "application-service",
        "audit-domain",
        "command",
        "command-handler",
        "coverage-analysis",
        "custom-validator",
        "domain-service",
        "entity",
        "event",
        "event-handler",
        "event-sourced-aggregate",
        "extract-bounded-context",
        "generate-test-scaffold",
        "message-enrichment",
        "process-manager",
        "projection",
        "projector",
        "query",
        "query-handler",
        "refactor-extract-value-object",
        "refactor-introduce-events",
        "refactor-move-logic-to-aggregate",
        "repository",
        "split-aggregate",
        "subscriber",
        "upcaster",
        "value-object",
    }
)


def _frontmatter(skill_md_text: str) -> str:
    """Return the YAML text between the first two ``---`` lines of a SKILL.md.

    Returns an empty string when the file has no frontmatter. The license check
    reads only this block. Teaching prose in the body then cannot change its
    result in either direction.
    """
    lines = skill_md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i])
    return ""


def _license_is_apache(skill_md_text: str) -> bool:
    """Return whether a SKILL.md declares the framework's Apache-2.0 license.

    The frontmatter needs a line that is exactly ``license: Apache-2.0``, so an
    ``Apache-2.0-only`` or ``-or-later`` suffix does not count. The frontmatter
    must not hold the word ``Proprietary``, the license the skills carried in
    their private source repo.
    """
    front = _frontmatter(skill_md_text)
    has_apache = any(
        line.strip() == "license: Apache-2.0" for line in front.splitlines()
    )
    return has_apache and "Proprietary" not in front


def test_pack_version_is_the_framework_version():
    # The pack ships inside the wheel, so its version is the framework version.
    assert protean.__version__ == dx.PACK_VERSION
    assert dx.PACK_VERSION


def test_pack_files_returns_the_pack_root():
    root = dx.pack_files()

    assert (root / dx.AGENTS_SOURCE).is_file()
    assert (root / dx.SKILLS_DIR).is_dir()


def test_load_agents_source_returns_the_guidance():
    text = dx.load_agents_source()

    assert "Protean agent instructions" in text
    assert "## Working with Protean" in text
    assert "dx-pack-seed" not in text


def test_read_pack_text_reads_a_nested_resource():
    text = dx.read_pack_text(dx.SKILLS_DIR, "protean-overview", dx.SKILL_FILE)

    assert "name: protean-overview" in text


@pytest.mark.parametrize("bad", ["..", ".", "", "a/b", "a\\b"])
def test_read_pack_text_rejects_path_traversal(bad):
    with pytest.raises(ValueError):
        dx.read_pack_text(dx.SKILLS_DIR, bad)


def test_iter_skills_lists_the_seed_skill():
    skills = dx.iter_skills()

    assert len(skills) > 0, "Expected at least the seed skill in the DX pack"
    assert "protean-overview" in skills


def test_iter_skills_lists_skill_dirs_only_and_sorts(tmp_path, monkeypatch):
    # A fake pack root keeps the test independent of the real pack. The skills
    # are created out of alphabetical order, so the result shows the sort.
    skills_root = tmp_path / pack.SKILLS_DIR
    for name in ("beta", "alpha"):
        (skills_root / name).mkdir(parents=True)
        (skills_root / name / pack.SKILL_FILE).write_text("# skill", encoding="utf-8")
    (skills_root / "README.md").write_text("not a skill", encoding="utf-8")
    (skills_root / "__pycache__").mkdir()

    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.iter_skills() == ["alpha", "beta"]


@requires_pack_on_disk
def test_iter_skills_returns_the_full_teaching_pack():
    skills = dx.iter_skills()
    on_disk = sorted(
        child.name
        for child in SKILLS_ROOT.iterdir()
        if child.is_dir() and (child / dx.SKILL_FILE).is_file()
    )

    assert skills == on_disk
    assert SEED_SKILL in skills
    missing = EXPECTED_TEACHING_SKILLS - set(skills)
    assert not missing, f"teaching skills missing from the pack: {sorted(missing)}"


@pytest.mark.parametrize("skill", dx.iter_skills())
def test_every_skill_declares_the_apache_license(skill):
    text = dx.read_pack_text(dx.SKILLS_DIR, skill, dx.SKILL_FILE)

    assert _license_is_apache(text), (
        f"{skill}/SKILL.md must declare license: Apache-2.0 and carry no "
        f"Proprietary marker"
    )


def test_license_check_rejects_non_apache_frontmatter():
    # These cases prove that the per-skill license test can fail.
    assert _license_is_apache("---\nname: x\nlicense: Apache-2.0\n---\n")
    assert not _license_is_apache("---\nname: x\nlicense: Proprietary\n---\n")
    assert not _license_is_apache("---\nname: x\n---\n# no license line\n")
    assert not _license_is_apache("---\nname: x\nlicense: Apache-2.0-only\n---\n")
    assert _license_is_apache(
        "---\nlicense: Apache-2.0\n---\nReads a Proprietary vendor file format.\n"
    )


@pytest.mark.parametrize(
    "text",
    ["", "license: Apache-2.0\n# Title\n", "---\nlicense: Apache-2.0\n# Title\n"],
)
def test_frontmatter_is_empty_when_the_file_has_none(text):
    assert _frontmatter(text) == ""


@requires_pack_on_disk
def test_every_teaching_skill_ships_a_references_layer():
    # A skill that loses its assets/ folder stays in this list and fails here.
    teaching_skills = [name for name in dx.iter_skills() if name != SEED_SKILL]
    assert teaching_skills, "no teaching skills found beyond the seed"

    for skill in teaching_skills:
        skill_dir = SKILLS_ROOT / skill
        assert (skill_dir / "assets").is_dir(), f"{skill} ships no assets/ layer"
        references = skill_dir / "references"
        assert references.is_dir(), f"{skill} ships no references/ layer"
        pages = sorted(references.glob("*.md"))
        assert pages, f"{skill}/references is empty"
        # An installed wheel reads its pages through the accessor too.
        for page in pages:
            text = dx.read_pack_text(dx.SKILLS_DIR, skill, "references", page.name)
            assert text.strip(), f"{skill}/references/{page.name} is empty"


@requires_pack_on_disk
def test_rules_layer_ships_the_cross_cutting_pattern_files():
    rules_dir = PACK_ROOT / RULES_DIR
    assert rules_dir.is_dir(), "the pack ships no rules/ layer"
    rule_files = sorted(rules_dir.glob("*.md"))
    assert len(rule_files) >= 12

    assert dx.read_pack_text(RULES_DIR, "protean-conventions.md")

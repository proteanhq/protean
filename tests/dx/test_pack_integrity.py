"""Check the internal references inside the DX pack.

``test_examples.py`` proves that every asset's ``domain.py`` builds a real domain.
``test_pack.py`` proves that the skill, references and rules layers survive a
re-sync. This module checks that a skill's own links point at files that exist.
It fails on a dangling internal reference, on an asset or reference page that no
skill links, and on a skill whose recipe does not link the shared verify step.

The negative tests run ``scan_pack`` on a small fake pack under ``tmp_path`` and
check that each finding names the skill and the token. The positive test runs it on the shipped pack.

The scanner reads internal references narrowly. A templated token in a code
fence (``<aggregate>.py``) or a bare filename in prose (``order_placed.py``) is
then no broken link. A token counts only when it is an inline markdown link
destination or an inline-code span. It must also resolve, against the directory
of its own file, to one of these:

- a bundled skill's ``SKILL.md``.
- a ``.py`` file under an ``assets/`` folder.
- a ``.md`` file under a ``references/`` folder.
- a top-level ``rules/*.md`` file.

The scanner strips a ``#anchor`` suffix first. It skips a token inside a fenced
code block or an HTML comment, because neither renders as a link on the page.
The verify check counts only a real link, and a path named in backticks is a
mention. Link syntax inside backticks renders as literal text. The scanner
removes code spans before it reads links.

The scanner reads ``[text](dest)`` and ``[text](dest "Title")``, and it parses
the destination apart from the title. It leaves out two standard forms on
purpose: a reference-style link (``[text][label]`` with a ``[label]: dest``
definition) and a destination with parentheses, spaces or angle brackets. The
pack uses neither form, and the skills keep to plain inline links, so a markdown
parser would add nothing here. A dangling target written in one of those forms
goes unseen.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

from protean import dx

# The tests read package data and never touch a Domain, so they skip the setup
# cost of the autouse test_domain fixture.
pytestmark = pytest.mark.no_test_domain

# The shared verify reference sits at the pack root under references/, so a skill
# reaches it with ../../references/verify-with-check.md.
SKILLS_DIR = "skills"
SKILL_FILE = "SKILL.md"
REFERENCES_DIR = "references"
ASSETS_DIR = "assets"
RULES_DIR = "rules"
VERIFY_REFERENCE = "verify-with-check.md"
HARDENING_BAR = "hardening-bar.md"
VERIFY_TARGET = f"{REFERENCES_DIR}/{VERIFY_REFERENCE}"

PACK_ROOT = Path(str(dx.pack_files()))

# The accessor promises no filesystem root, and a zip install has none.
# The positive test walks the pack tree and skips on a zip install. CI installs
# the pack unzipped.
requires_pack_on_disk = pytest.mark.skipif(
    not PACK_ROOT.is_dir(),
    reason="DX pack is not unpacked on disk; the integrity guard walks the pack tree",
)

# The pattern captures ``dest`` from both ``](dest)`` and ``](dest "Title")``.
# Otherwise the token of a titled link carries whitespace, and the template
# filter drops it.
_LINK = re.compile(r"""\]\(\s*([^()\s]*?)\s*(?:"[^"]*"|'[^']*')?\s*\)""")
_INLINE_CODE = re.compile(r"`([^`]+)`")
# An HTML comment, closed or running to the end of the file. A renderer hides it,
# so a link inside it is no link on the page. A renderer also hides everything
# after an unclosed comment. The rule for an unclosed fence is the same.
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# A token carrying any of these is a template or a glob, not a concrete path.
_TEMPLATE = re.compile(r"[<>*|\s]")
_FENCE_MARKERS = ("```", "~~~")


@dataclass(frozen=True)
class Reference:
    """One recognized internal reference found inside a pack file."""

    skill: str  # the skill whose SKILL.md or references/ page holds the token
    source: str  # the pack-relative file the token was found in
    token: str  # the token exactly as written, before anchor stripping
    target: str  # the pack-relative path the token resolves to (posix)
    kind: str  # "skill" | "asset" | "reference" | "rules"
    from_link: bool  # True for a markdown link destination, False for code span


@dataclass
class PackIntegrityReport:
    """The outcome of walking the pack for reference integrity."""

    skills: list[str]
    references: list[Reference]
    dangling: list[Reference]
    orphans: list[str]
    skills_missing_verify: list[str]

    def dangling_messages(self) -> list[str]:
        return [
            f"{ref.skill}: {ref.source} links {ref.token!r}, which does not "
            f"resolve (target {ref.target})"
            for ref in self.dangling
        ]


def _lines_outside_fences(text: str) -> list[str]:
    """Return the lines of ``text`` outside fenced code blocks, without the fence lines.

    Only a line that starts with the opening marker closes a fence. A ~~~ block
    is the standard way to quote a ``` example, so a different marker inside the
    block is content. An unclosed fence drops the rest of the file. A token
    in an unclosed code block still does not count.
    """
    outside: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            opener = next(
                (marker for marker in _FENCE_MARKERS if stripped.startswith(marker)),
                None,
            )
            if opener is not None:
                fence = opener
                continue
            outside.append(line)
        elif stripped.startswith(fence):
            fence = None
    return outside


def _raw_tokens(text: str) -> list[tuple[str, bool]]:
    """Return ``(token, from_link)`` for each link and code span outside fences.

    The function drops fences off the raw lines before it removes HTML comments.
    A comment that opens inside a fence then cannot remove a fence marker and
    break the fence tracking.

    If the scanner read links inside backticks, a quoted example would satisfy
    the verify check. It would also raise a dangling finding for the path it
    names.
    """
    body = _HTML_COMMENT.sub("", "\n".join(_lines_outside_fences(text)))
    spans = [match.group(1).strip() for match in _INLINE_CODE.finditer(body)]
    outside_code = _INLINE_CODE.sub(" ", body)
    tokens: list[tuple[str, bool]] = [
        (match.group(1).strip(), True) for match in _LINK.finditer(outside_code)
    ]
    tokens += [(span, False) for span in spans]
    return tokens


def _classify(
    root: Path, skill: str, source: Path, token: str, from_link: bool
) -> Reference | None:
    """Return the token as a recognized internal reference, or ``None``.

    The token resolves against the directory of its own file. A link to a peer
    skill's reference page (``../peer/references/page.md`` from a SKILL.md) then
    resolves to the folder of that peer skill.
    """
    stripped = token.split("#", 1)[0].strip()
    if not stripped or _TEMPLATE.search(stripped):
        return None
    if stripped.startswith(("http://", "https://", "mailto:", "/")):
        return None
    if not stripped.endswith((".md", ".py")):
        return None

    resolved = (source.parent / stripped).resolve()
    try:
        rel = resolved.relative_to(root)
    except ValueError:
        return None

    parts = rel.parts
    if rel.name == SKILL_FILE:
        kind = "skill"
    elif stripped.endswith(".py") and ASSETS_DIR in parts:
        kind = "asset"
    elif stripped.endswith(".md") and REFERENCES_DIR in parts:
        kind = "reference"
    elif stripped.endswith(".md") and len(parts) == 2 and parts[0] == RULES_DIR:
        kind = "rules"
    else:
        return None

    return Reference(
        skill=skill,
        source=source.relative_to(root).as_posix(),
        token=token,
        target=rel.as_posix(),
        kind=kind,
        from_link=from_link,
    )


def _references_in(root: Path, skill: str, source: Path) -> list[Reference]:
    """Return every recognized internal reference in one pack file."""
    text = source.read_text(encoding="utf-8")
    found: list[Reference] = []
    for token, from_link in _raw_tokens(text):
        ref = _classify(root, skill, source, token, from_link)
        if ref is not None:
            found.append(ref)
    return found


def _skill_sources(skill_dir: Path) -> list[Path]:
    """Return the files scanned for one skill: its SKILL.md and its reference pages.

    Pack-level references and rules are link targets and never sources. A note
    that mentions a file name in prose then cannot raise a false dangling finding.
    A directory with a .md name is no page, so the function reads only files.
    """
    sources = [skill_dir / SKILL_FILE]
    sources += sorted(
        path for path in (skill_dir / REFERENCES_DIR).glob("*.md") if path.is_file()
    )
    return sources


def _reachable_files(root: Path, skill: str, skill_dir: Path) -> set[str]:
    """Return the pack-relative asset and reference files the skill's SKILL.md reaches.

    A reference page that the SKILL.md reaches can name further files, such as an asset via
    ``../assets/x.py`` or a sibling page via ``./y.md``. Only targets inside this
    skill count. A cross-skill link is out of scope here.
    """
    prefix = f"{SKILLS_DIR}/{skill}/"
    reachable: set[str] = set()
    frontier: list[Path] = [skill_dir / SKILL_FILE]
    scanned: set[str] = set()
    while frontier:
        source = frontier.pop()
        key = source.as_posix()
        if key in scanned:
            continue
        scanned.add(key)
        for ref in _references_in(root, skill, source):
            if ref.kind not in ("asset", "reference"):
                continue
            if not ref.target.startswith(prefix):
                continue
            reachable.add(ref.target)
            target_path = root / ref.target
            if ref.kind == "reference" and target_path.is_file():
                frontier.append(target_path)
    return reachable


def _skill_asset_and_reference_files(root: Path, skill_dir: Path) -> list[str]:
    """Return the pack-relative asset and reference files a skill ships.

    The asset files are every ``.py`` file under ``assets/`` at any depth,
    apart from ``__init__.py`` package markers, which are never linked.
    """
    files: list[str] = [
        path.relative_to(root).as_posix()
        for path in sorted((skill_dir / ASSETS_DIR).rglob("*.py"))
        if path.is_file() and path.name != "__init__.py"
    ]
    files += [
        path.relative_to(root).as_posix()
        for path in sorted((skill_dir / REFERENCES_DIR).glob("*.md"))
        if path.is_file()
    ]
    return files


def _skill_references(
    root: Path, skill: str, skill_dir: Path
) -> tuple[list[Reference], set[str]]:
    """Return a skill's references and the targets its SKILL.md links to."""
    references: list[Reference] = []
    skill_md_targets: set[str] = set()
    for source in _skill_sources(skill_dir):
        for ref in _references_in(root, skill, source):
            references.append(ref)
            if source.name == SKILL_FILE and ref.from_link:
                skill_md_targets.add(ref.target)
    return references, skill_md_targets


def _orphans(root: Path, skill: str, skill_dir: Path) -> list[str]:
    """Return the skill's asset and reference files its SKILL.md cannot reach."""
    reachable = _reachable_files(root, skill, skill_dir)
    return [
        shipped
        for shipped in _skill_asset_and_reference_files(root, skill_dir)
        if shipped not in reachable
    ]


def scan_pack(pack_root: Path) -> PackIntegrityReport:
    """Walk the pack and report its reference integrity."""
    root = pack_root.resolve()
    skills_root = root / SKILLS_DIR
    skills = sorted(
        child.name
        for child in skills_root.iterdir()
        if child.is_dir() and (child / SKILL_FILE).is_file()
    )

    references: list[Reference] = []
    dangling: list[Reference] = []
    orphans: list[str] = []
    skills_missing_verify: list[str] = []

    for skill in skills:
        skill_dir = skills_root / skill
        skill_references, skill_md_targets = _skill_references(root, skill, skill_dir)
        references += skill_references
        dangling += [
            ref for ref in skill_references if not (root / ref.target).is_file()
        ]
        if VERIFY_TARGET not in skill_md_targets:
            skills_missing_verify.append(skill)
        orphans += _orphans(root, skill, skill_dir)

    return PackIntegrityReport(
        skills=skills,
        references=references,
        dangling=dangling,
        orphans=orphans,
        skills_missing_verify=skills_missing_verify,
    )


@requires_pack_on_disk
def test_shipped_pack_has_no_dangling_references():
    report = scan_pack(PACK_ROOT)

    assert report.dangling == [], "dangling internal references:\n" + "\n".join(
        report.dangling_messages()
    )


@requires_pack_on_disk
def test_shipped_pack_has_no_orphaned_files():
    report = scan_pack(PACK_ROOT)

    assert report.orphans == [], (
        "asset or reference files no SKILL.md reaches:\n" + "\n".join(report.orphans)
    )


@requires_pack_on_disk
def test_every_shipped_skill_links_the_verify_reference():
    report = scan_pack(PACK_ROOT)

    assert report.skills_missing_verify == [], (
        "skills that do not link the shared verify reference:\n"
        + "\n".join(report.skills_missing_verify)
    )


@requires_pack_on_disk
def test_shipped_pack_scan_is_not_vacuous():
    # A scanner that matched nothing would pass the three tests above.
    report = scan_pack(PACK_ROOT)

    on_disk = sorted(
        child.name
        for child in (PACK_ROOT / SKILLS_DIR).iterdir()
        if child.is_dir() and (child / SKILL_FILE).is_file()
    )
    assert report.skills == on_disk
    assert len(report.skills) >= 30
    # Each minimum count is a little below the count in the shipped pack. A
    # per-kind minimum also fails when the matcher drops a single kind.
    assert len(report.references) >= 700
    by_kind = Counter(ref.kind for ref in report.references)
    assert by_kind["skill"] >= 100
    assert by_kind["reference"] >= 350
    assert by_kind["asset"] >= 180


@requires_pack_on_disk
def test_verify_reference_is_present_and_non_empty():
    # An installed wheel reads its pages through the accessor too.
    text = dx.read_pack_text(REFERENCES_DIR, VERIFY_REFERENCE)

    assert text.strip(), "the shared verify reference is empty"
    assert "check" in text


def test_verify_reference_names_the_stop_level_and_a_named_domain():
    # The stop rule is "no error or warning", so the command the reference
    # gives must filter at that level. Info diagnostics are often kept on
    # purpose and would otherwise read as work left to do. A module that
    # defines more than one domain needs the `module:name` form of --domain.
    text = dx.read_pack_text(REFERENCES_DIR, VERIFY_REFERENCE)

    assert "--level=warning" in text
    domains = re.findall(r"--domain=(\S+?)[`\s]", text)
    assert domains, "the verify reference names no --domain value"
    assert any(":" in value for value in domains), (
        f"no --domain value in the verify reference names a domain: {domains}"
    )
    # Stopping only when check reports nothing would make an agent fix warnings
    # that were there before its change.
    prose = " ".join(text.split())
    assert "reports no error or warning that your change introduced" in prose
    # The MCP check tool takes no level, so the reference must say to skip the
    # info-level diagnostics it returns.
    assert "Skip those, the same as `--level=warning`" in prose


@requires_pack_on_disk
def test_hardening_bar_note_names_the_guards_that_enforce_it():
    # The hardening-bar note is a page for the maintainer. It belongs to the pack
    # and stays out of the guidance rendered into a user's project, so AGENTS.md
    # does not link it. test_agents_source_carries_no_relative_link shows why a
    # link there breaks. Each clause of the note names the test that enforces it.
    # A clause with no named test then shows as a gap.
    text = dx.read_pack_text(REFERENCES_DIR, HARDENING_BAR)
    assert text.strip(), "the hardening-bar note is empty"

    for guard in (
        "tests/dx/test_examples.py",
        "tests/dx/test_pack_integrity.py",
        "tests/dx/test_diagnostic_codes.py",
        "tests/dx/test_skill_snippets.py",
        "tests/dx/test_asset_diagnostics.py",
        "tests/dx/test_skill_frontmatter.py",
    ):
        assert guard in text, f"the hardening-bar note does not name {guard}"


@requires_pack_on_disk
def test_agents_source_carries_no_relative_link():
    # ``render_agents_body`` embeds this source verbatim into a project's
    # AGENTS.md, .cursor/rules/protean.mdc, and .github/copilot-instructions.md.
    # None of those files has the pack beside it. Each file resolves a relative
    # link from a different directory. A pack-relative link in the source then
    # breaks in all three generated files. Only an absolute URL and an
    # in-page #anchor survive the render.
    source = dx.load_agents_source()

    relative = [
        token
        for token, from_link in _raw_tokens(source)
        if from_link and not token.startswith(("http://", "https://", "mailto:", "#"))
    ]

    assert relative == [], (
        "AGENTS.md is rendered into a project, where these links cannot "
        "resolve:\n" + "\n".join(relative)
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# A recipe tail that links the shared verify reference, so a fixture skill is
# clean on the verify check and only the break under test shows up.
_VERIFY_LINK = f"\n\n## Verify\n\n- [verify](../../{VERIFY_TARGET})\n"


def _make_pack(tmp_path: Path) -> Path:
    root = tmp_path / "pack"
    _write(root / REFERENCES_DIR / VERIFY_REFERENCE, "# Verify\n\nRun check.\n")
    return root


def _add_skill(
    root: Path,
    name: str,
    body: str,
    *,
    link_verify: bool = True,
    assets: dict[str, str] | None = None,
    references: dict[str, str] | None = None,
) -> None:
    text = f"---\nname: {name}\n---\n\n# {name}\n\n{body}"
    if link_verify:
        text += _VERIFY_LINK
    _write(root / SKILLS_DIR / name / SKILL_FILE, text)
    for filename, content in (assets or {}).items():
        _write(root / SKILLS_DIR / name / ASSETS_DIR / filename, content)
    for filename, content in (references or {}).items():
        _write(root / SKILLS_DIR / name / REFERENCES_DIR / filename, content)


def test_clean_fixture_passes(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See [page](references/page.md) and [example](assets/example.py).",
        assets={"example.py": "x = 1\n"},
        references={"page.md": "A page.\n"},
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == []
    assert report.skills_missing_verify == []


def test_dangling_cross_link_is_named(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "See [gone](../nonexistent/SKILL.md).")

    report = scan_pack(root)

    assert len(report.dangling) == 1
    finding = report.dangling[0]
    assert finding.skill == "alpha"
    assert finding.token == "../nonexistent/SKILL.md"
    messages = "\n".join(report.dangling_messages())
    assert "alpha" in messages and "../nonexistent/SKILL.md" in messages


def test_missing_referenced_file_is_named(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "See [missing](references/missing.md).")

    report = scan_pack(root)

    assert len(report.dangling) == 1
    finding = report.dangling[0]
    assert finding.skill == "alpha"
    assert finding.token == "references/missing.md"


def test_titled_link_target_is_scanned(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", 'See [missing](references/missing.md "A guide").')

    report = scan_pack(root)

    assert len(report.dangling) == 1
    finding = report.dangling[0]
    assert finding.skill == "alpha"
    assert finding.token == "references/missing.md"


def test_titled_link_reaches_its_target(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See the [guide](references/page.md 'The guide').",
        references={"page.md": "A page.\n"},
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == []


def test_reference_style_link_is_outside_the_contract(tmp_path):
    # This test fixes the scope limit that the module docstring states. If the pack
    # adopts reference-style links, the scanner must read them and this test
    # changes with it.
    root = _make_pack(tmp_path)
    body = "See [the guide][g].\n\n[g]: references/missing.md\n"
    _add_skill(root, "alpha", body)

    report = scan_pack(root)

    assert report.dangling == []
    assert [ref.target for ref in report.references if "missing" in ref.target] == []


def test_orphaned_asset_is_named(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "No links here.", assets={"orphan/domain.py": "x = 1\n"})

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == [f"{SKILLS_DIR}/alpha/{ASSETS_DIR}/orphan/domain.py"]


@pytest.mark.parametrize(
    "orphan", ["shop/sales/domain.py", "scaffold_x/tests/test_order.py"]
)
def test_orphaned_nested_asset_is_named(tmp_path, orphan):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See [example](assets/shop/domain.py).",
        assets={"shop/domain.py": "x = 1\n", orphan: "x = 1\n"},
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == [f"{SKILLS_DIR}/alpha/{ASSETS_DIR}/{orphan}"]


def test_skill_missing_verify_link_is_named(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "A recipe with no verify link.", link_verify=False)

    report = scan_pack(root)

    assert report.dangling == []
    assert report.skills_missing_verify == ["alpha"]


def test_peer_skill_reference_link_resolves(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "beta",
        "Beta body.",
        references={"guide.md": "Beta guide.\n"},
    )
    _add_skill(root, "alpha", "See [beta guide](../beta/references/guide.md).")

    report = scan_pack(root)

    assert report.dangling == []


def test_reachable_through_reference_page_is_not_orphaned(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See the [guide](references/guide.md).",
        assets={"deep.py": "x = 1\n"},
        references={"guide.md": "Runnable: [example](../assets/deep.py).\n"},
    )

    report = scan_pack(root)

    assert report.orphans == []


def test_anchor_suffix_is_stripped_before_resolving(tmp_path):
    # Without the anchor strip, the token keeps its #a-heading tail. The tail
    # fails the .md and .py suffix filter. The scanner would then drop the token, and
    # page.md would show as an orphan.
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See [section](references/page.md#a-heading).",
        references={"page.md": "A page.\n"},
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == []
    resolved = [ref.target for ref in report.references]
    assert f"{SKILLS_DIR}/alpha/{REFERENCES_DIR}/page.md" in resolved


def test_token_only_inside_a_fence_does_not_count(tmp_path):
    root = _make_pack(tmp_path)
    body = "Here is code:\n\n```python\n# see assets/fenced.py\n```\n"
    _add_skill(root, "alpha", body, assets={"fenced.py": "x = 1\n"})

    report = scan_pack(root)

    assert report.orphans == [f"{SKILLS_DIR}/alpha/{ASSETS_DIR}/fenced.py"]


def test_bare_filename_in_prose_is_not_a_reference(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "Name the file `order_placed.py` in your aggregate.")

    report = scan_pack(root)

    assert report.dangling == []


def test_rules_link_resolves(tmp_path):
    root = _make_pack(tmp_path)
    _write(root / RULES_DIR / "naming.md", "Naming rule.\n")
    _add_skill(root, "alpha", "Follow [naming](../../rules/naming.md).")

    report = scan_pack(root)

    assert report.dangling == []
    resolved = [(ref.kind, ref.target) for ref in report.references]
    assert ("rules", f"{RULES_DIR}/naming.md") in resolved


def test_dangling_rules_link_is_named(tmp_path):
    # The rules kind on the finding names the layer that holds the broken link.
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "Follow [gone](../../rules/missing.md).")

    report = scan_pack(root)

    assert len(report.dangling) == 1
    finding = report.dangling[0]
    assert finding.skill == "alpha"
    assert finding.kind == "rules"
    assert finding.token == "../../rules/missing.md"


def test_fence_closes_only_with_its_own_marker(tmp_path):
    root = _make_pack(tmp_path)
    body = (
        "Quoting a fence:\n\n"
        "~~~markdown\n"
        "```python\n"
        "# see [missing](references/gone.md)\n"
        "```\n"
        "[also missing](references/also-gone.md)\n"
        "~~~\n\n"
        "Back in prose.\n"
    )
    _add_skill(root, "alpha", body)

    report = scan_pack(root)

    assert report.dangling == []
    assert [ref.target for ref in report.references if "gone" in ref.target] == []


def test_verify_mention_in_backticks_does_not_count_as_a_link(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        f"Read `../../{VERIFY_TARGET}` when you are done.",
        link_verify=False,
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.skills_missing_verify == ["alpha"]


def test_verify_link_syntax_in_a_code_span_does_not_count_as_a_link(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        f"Write `[verify](../../{VERIFY_TARGET})` in your recipe.",
        link_verify=False,
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.skills_missing_verify == ["alpha"]


def test_link_syntax_in_a_code_span_raises_no_dangling_finding(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "Write it as `[page](references/missing.md)`.")

    report = scan_pack(root)

    assert report.dangling == []
    assert [ref.target for ref in report.references if "missing" in ref.target] == []


def test_code_span_inside_link_text_keeps_the_link(tmp_path):
    # Removing code spans must keep a link whose text is a code span.
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        "See [`page.md`](references/page.md).",
        references={"page.md": "A page.\n"},
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == []
    assert f"{SKILLS_DIR}/alpha/{REFERENCES_DIR}/page.md" in [
        ref.target for ref in report.references if ref.from_link
    ]


def test_directory_named_like_a_page_does_not_resolve(tmp_path):
    # A directory with a .md name resolves on disk but holds no page, so the link
    # still dangles.
    root = _make_pack(tmp_path)
    _add_skill(root, "alpha", "See [page](references/page.md).")
    (root / SKILLS_DIR / "alpha" / REFERENCES_DIR / "page.md").mkdir(parents=True)

    report = scan_pack(root)

    assert len(report.dangling) == 1
    assert report.dangling[0].token == "references/page.md"


def test_token_only_inside_an_html_comment_does_not_count(tmp_path):
    root = _make_pack(tmp_path)
    body = (
        "Prose.\n\n"
        "<!-- [example](assets/hidden.py) and [gone](references/gone.md) -->\n\n"
        "More prose.\n"
    )
    _add_skill(root, "alpha", body, assets={"hidden.py": "x = 1\n"})

    report = scan_pack(root)

    assert report.dangling == []
    assert report.orphans == [f"{SKILLS_DIR}/alpha/{ASSETS_DIR}/hidden.py"]


def test_commented_out_verify_link_does_not_satisfy_the_check(tmp_path):
    root = _make_pack(tmp_path)
    _add_skill(
        root,
        "alpha",
        f"<!--\n## Verify\n\n- [verify](../../{VERIFY_TARGET})\n-->\n",
        link_verify=False,
    )

    report = scan_pack(root)

    assert report.dangling == []
    assert report.skills_missing_verify == ["alpha"]


def test_unterminated_html_comment_hides_the_rest_of_the_file(tmp_path):
    root = _make_pack(tmp_path)
    body = "Prose.\n\n<!-- a note that never closes\n\n[gone](references/gone.md)\n"
    _add_skill(root, "alpha", body)

    report = scan_pack(root)

    assert report.dangling == []
    assert [ref.target for ref in report.references if "gone" in ref.target] == []


def test_html_comment_inside_a_fence_does_not_disturb_the_fence(tmp_path):
    root = _make_pack(tmp_path)
    body = (
        "Quoting a comment:\n\n"
        "```markdown\n"
        "<!-- a hidden note\n"
        "```\n\n"
        "See [missing](references/gone.md).\n"
    )
    _add_skill(root, "alpha", body)

    report = scan_pack(root)

    assert len(report.dangling) == 1
    assert report.dangling[0].token == "references/gone.md"

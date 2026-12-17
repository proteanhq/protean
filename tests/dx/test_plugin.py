"""Tests for the Claude Code plugin renderer and the ``dx build-plugin`` verb."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

import protean
from protean.cli.dx import app
from protean.dx.pack import (
    PACK_VERSION,
    REFERENCES_DIR,
    SKILL_FILE,
    SKILLS_DIR,
    iter_skills,
    pack_files,
)
from protean.dx.plugin import (
    MARKETPLACE_PATH,
    PLUGIN_MANIFEST_PATH,
    PLUGIN_NAME,
    PLUGIN_REFERENCES_ROOT,
    PLUGIN_ROOT,
    PLUGIN_SKILLS_ROOT,
    PLUGIN_SOURCE,
    _iter_pack_files,
    _prune_empty_dirs,
    _ships,
    marketplace_manifest,
    plugin_drift,
    plugin_manifest,
    render_plugin_files,
    write_plugin,
)

# Neither the renderer nor the CLI verbs load a domain.
pytestmark = pytest.mark.no_test_domain

runner = CliRunner()

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _flat(output: str) -> str:
    """Return CLI output with newlines removed, so a line Rich wrapped at the terminal width matches."""
    return output.replace("\n", "")


def test_repo_plugin_tree_matches_the_render() -> None:
    # A drift in ``.claude-plugin/marketplace.json`` or ``plugins/protean/`` gives
    # an installer a stale plugin.
    # ``test_repo_mcp_json_matches_what_the_renderer_writes`` checks the MCP
    # config the same way.
    assert plugin_drift(_REPO_ROOT, PACK_VERSION) == []


def test_committed_plugin_version_tracks_the_framework_version() -> None:
    """Fail on a release bump when ``.bumpversion.toml`` lacks the entry that stamps the plugin manifest."""
    manifest = json.loads(
        (_REPO_ROOT / PLUGIN_MANIFEST_PATH).read_text(encoding="utf-8")
    )
    assert manifest["version"] == protean.__version__


def test_every_skill_projects_a_skill_md() -> None:
    skills = iter_skills()
    assert len(skills) > 0, "expected the pack to carry skills"

    rendered = render_plugin_files(PACK_VERSION)
    rendered_skill_mds = {
        path
        for path in rendered
        if path.startswith(f"{PLUGIN_SKILLS_ROOT}/") and path.endswith(f"/{SKILL_FILE}")
    }
    expected = {f"{PLUGIN_SKILLS_ROOT}/{name}/{SKILL_FILE}" for name in skills}
    assert rendered_skill_mds == expected


def test_skill_with_assets_and_references_projects_them() -> None:
    rendered = render_plugin_files(PACK_VERSION)
    projector_files = {
        path for path in rendered if path.startswith(f"{PLUGIN_SKILLS_ROOT}/projector/")
    }
    assert f"{PLUGIN_SKILLS_ROOT}/projector/{SKILL_FILE}" in projector_files
    assert any("/assets/" in path for path in projector_files)
    assert any("/references/" in path for path in projector_files)


def test_pack_level_references_are_projected() -> None:
    # Skills link into the shared ``references/``, so a render without it leaves
    # each such link dead.
    rendered = render_plugin_files(PACK_VERSION)
    source_root = pack_files() / REFERENCES_DIR
    names = sorted(entry.name for entry in source_root.iterdir() if entry.is_file())
    assert names, "expected the pack to carry shared references"

    for name in names:
        path = f"{PLUGIN_REFERENCES_ROOT}/{name}"
        assert path in rendered
        assert rendered[path] == (source_root / name).read_bytes()


def test_relative_links_resolve_inside_the_render() -> None:
    # Claude Code loads the rendered SKILL.md files, and an installed plugin
    # shows an unresolved link as a dead link.
    rendered = render_plugin_files(PACK_VERSION)

    checked = 0
    dangling: list[str] = []
    for path, data in rendered.items():
        if not path.endswith(".md"):
            continue
        for target in _relative_link_targets(data.decode("utf-8")):
            checked += 1
            if not _resolves_in_render(path, target, rendered):
                dangling.append(f"{path} -> {target}")

    assert checked
    assert dangling == []


_LINK_PATTERN = re.compile(r"\]\(([^)]+)\)")


def _relative_link_targets(text: str) -> list[str]:
    """Return the link targets in ``text`` that are not URLs or bare anchors, without their ``#`` part."""
    targets = []
    for link in _LINK_PATTERN.findall(text):
        link = link.strip()
        # A target can sit in angle brackets, as in "[a](<b c.md>)", or carry a
        # title, as in "[a](b.md "title")".
        if link.startswith("<"):
            link = link[1:].split(">", 1)[0]
        else:
            link = link.split(maxsplit=1)[0] if link else ""
        target = link.split("#", 1)[0]
        if target and not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target):
            targets.append(target)
    return targets


def _resolves_in_render(path: str, target: str, rendered: dict[str, bytes]) -> bool:
    resolved = posixpath.normpath(f"{path}/../{target}")
    if target.endswith("/"):
        return any(p.startswith(f"{resolved}/") for p in rendered)
    return resolved in rendered


SCAFFOLDS = ("aggregate_unit", "command_flow", "event_driven_flow")


def test_no_package_marker_is_projected_outside_the_scaffolds() -> None:
    # The pack's other ``__init__.py`` files exist only because it ships as
    # package data under ``src/protean``.
    rendered = render_plugin_files(PACK_VERSION)
    markers = sorted(path for path in rendered if path.endswith("/__init__.py"))
    assert markers == [
        f"{PLUGIN_SKILLS_ROOT}/generate-test-scaffold/assets/scaffold_{name}/myapp/__init__.py"
        for name in SCAFFOLDS
    ]
    assert f"{PLUGIN_SKILLS_ROOT}/aggregate/assets/__init__.py" not in rendered
    assert (
        pack_files()
        .joinpath(SKILLS_DIR, "aggregate", "assets", "__init__.py")
        .is_file()
    )


def test_ships_keeps_only_the_scaffold_package_markers() -> None:
    assert _ships("generate-test-scaffold/assets/scaffold_x/myapp/__init__.py")
    assert _ships("aggregate/assets/aggregate_basic/domain.py")
    assert not _ships("generate-test-scaffold/assets/__init__.py")
    assert not _ships("generate-test-scaffold/assets/scaffold_x/__init__.py")
    assert not _ships("generate-test-scaffold/assets/scaffold_x/tests/__init__.py")
    assert not _ships("aggregate/assets/__init__.py")
    assert not _ships("references/__init__.py")


def test_bytecode_cache_is_not_projected(tmp_path: Path) -> None:
    assets = tmp_path / "assets"
    (assets / "__pycache__").mkdir(parents=True)
    (assets / "example.py").write_text("x = 1\n", encoding="utf-8")
    (assets / "__pycache__" / "example.cpython-314.pyc").write_bytes(b"\x00")

    assert [relative for relative, _ in _iter_pack_files(tmp_path)] == [
        "assets/example.py"
    ]


def test_skill_files_are_copied_verbatim() -> None:
    # Re-encoded text would give different bytes on different platforms and break
    # the byte-exact drift guard.
    rendered = render_plugin_files(PACK_VERSION)
    source = (pack_files() / SKILLS_DIR / "aggregate" / SKILL_FILE).read_bytes()
    assert rendered[f"{PLUGIN_SKILLS_ROOT}/aggregate/{SKILL_FILE}"] == source


def test_marketplace_manifest_shape() -> None:
    manifest = marketplace_manifest()
    assert manifest["name"] == "proteanhq"
    assert manifest["owner"]["name"] == "Protean HQ"
    assert len(manifest["plugins"]) == 1
    plugin = manifest["plugins"][0]
    assert plugin["name"] == PLUGIN_NAME
    assert plugin["source"] == PLUGIN_SOURCE


def test_plugin_manifest_shape() -> None:
    manifest = plugin_manifest("1.2.3")
    assert manifest["name"] == PLUGIN_NAME
    assert manifest["license"] == "Apache-2.0"
    assert manifest["author"]["name"] == "Protean HQ"
    assert manifest["version"] == "1.2.3"


def test_committed_marketplace_names_the_plugin_source() -> None:
    manifest = json.loads((_REPO_ROOT / MARKETPLACE_PATH).read_text(encoding="utf-8"))
    assert manifest["name"] == "proteanhq"
    assert [p["source"] for p in manifest["plugins"]] == [PLUGIN_SOURCE]


def test_check_passes_on_the_committed_tree() -> None:
    result = runner.invoke(app, ["build-plugin", "--check", "-o", str(_REPO_ROOT)])
    assert result.exit_code == 0, result.output
    assert "up to date" in _flat(result.output)


def test_check_reports_drift_on_a_stale_tree_and_writes_nothing(
    tmp_path: Path,
) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    manifest = tmp_path / PLUGIN_MANIFEST_PATH
    stale = '{\n  "name": "protean",\n  "version": "0.0.0"\n}\n'
    manifest.write_text(stale, encoding="utf-8")

    result = runner.invoke(app, ["build-plugin", "--check", "-o", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "drift" in _flat(result.output).lower()
    assert manifest.read_text(encoding="utf-8") == stale


def test_check_reports_an_extra_file_as_drift(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    orphan = tmp_path / PLUGIN_SKILLS_ROOT / "ghost" / SKILL_FILE
    orphan.parent.mkdir(parents=True)
    orphan.write_text("stale skill\n", encoding="utf-8")

    result = runner.invoke(app, ["build-plugin", "--check", "-o", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "extra" in _flat(result.output)


def test_build_then_check_round_trips_clean(tmp_path: Path) -> None:
    write_result = runner.invoke(app, ["build-plugin", "-o", str(tmp_path)])
    assert write_result.exit_code == 0, write_result.output
    assert (tmp_path / MARKETPLACE_PATH).is_file()

    check_result = runner.invoke(app, ["build-plugin", "--check", "-o", str(tmp_path)])
    assert check_result.exit_code == 0, check_result.output


def test_build_prunes_a_file_the_render_no_longer_produces(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    orphan = tmp_path / PLUGIN_SKILLS_ROOT / "ghost" / SKILL_FILE
    orphan.parent.mkdir(parents=True)
    orphan.write_text("stale skill\n", encoding="utf-8")

    result = runner.invoke(app, ["build-plugin", "-o", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert not orphan.exists()
    assert not orphan.parent.exists()


def test_build_prunes_a_dropped_skill_with_a_subdirectory(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    skill_dir = tmp_path / PLUGIN_SKILLS_ROOT / "ghost"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / SKILL_FILE).write_text("stale skill\n", encoding="utf-8")
    (skill_dir / "references" / "notes.md").write_text("stale\n", encoding="utf-8")

    result = runner.invoke(app, ["build-plugin", "-o", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert not (skill_dir / "references").exists()
    assert not skill_dir.exists()


def test_write_prunes_a_dropped_skill_nested_several_levels(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    skill_dir = tmp_path / PLUGIN_SKILLS_ROOT / "ghost"
    nested = skill_dir / "references" / "sub"
    nested.mkdir(parents=True)
    (nested / "notes.md").write_text("stale\n", encoding="utf-8")

    write_plugin(tmp_path, PACK_VERSION)

    assert not skill_dir.exists()
    assert (tmp_path / PLUGIN_SKILLS_ROOT).is_dir()


def test_build_keeps_a_dropped_skill_directory_that_holds_a_bytecode_cache(
    tmp_path: Path,
) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    skill_dir = tmp_path / PLUGIN_SKILLS_ROOT / "ghost"
    cache = skill_dir / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "x.cpython-314.pyc").write_bytes(b"\x00")
    (skill_dir / SKILL_FILE).write_text("stale skill\n", encoding="utf-8")
    (skill_dir / "references").mkdir()

    write_plugin(tmp_path, PACK_VERSION)

    assert not (skill_dir / SKILL_FILE).exists()
    assert not (skill_dir / "references").exists()
    assert (cache / "x.cpython-314.pyc").is_file()


def test_check_ignores_a_bytecode_cache_in_the_tree(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    cache = tmp_path / PLUGIN_SKILLS_ROOT / "aggregate" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "example.cpython-314.pyc").write_bytes(b"\x00")

    assert plugin_drift(tmp_path, PACK_VERSION) == []


def test_a_bytecode_cache_above_the_checkout_hides_nothing(tmp_path: Path) -> None:
    """A checkout under a ``__pycache__`` directory still sees and prunes orphans."""
    root = tmp_path / "__pycache__" / "repo"
    write_plugin(root, PACK_VERSION)
    orphan = root / PLUGIN_SKILLS_ROOT / "ghost" / SKILL_FILE
    orphan.parent.mkdir(parents=True)
    orphan.write_text("stale skill\n", encoding="utf-8")

    assert plugin_drift(root, PACK_VERSION) == [
        f"extra {PLUGIN_SKILLS_ROOT}/ghost/{SKILL_FILE}"
    ]

    write_plugin(root, PACK_VERSION)

    assert not orphan.exists()


def test_drift_reports_a_missing_file(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    (tmp_path / PLUGIN_MANIFEST_PATH).unlink()

    drift = plugin_drift(tmp_path, PACK_VERSION)

    assert f"missing {PLUGIN_MANIFEST_PATH}" in drift


def test_drift_writes_nothing_to_a_drifted_tree(tmp_path: Path) -> None:
    write_plugin(tmp_path, PACK_VERSION)
    (tmp_path / PLUGIN_MANIFEST_PATH).write_text("stale\n", encoding="utf-8")
    (tmp_path / MARKETPLACE_PATH).unlink()
    orphan = tmp_path / PLUGIN_SKILLS_ROOT / "ghost" / SKILL_FILE
    orphan.parent.mkdir(parents=True)
    orphan.write_text("stale skill\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    assert plugin_drift(tmp_path, PACK_VERSION) != []

    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_build_exits_2_when_the_target_cannot_be_written(tmp_path: Path) -> None:
    # A regular file where the ``.claude-plugin`` directory goes makes the first
    # mkdir raise.
    (tmp_path / ".claude-plugin").write_text("not a directory", encoding="utf-8")

    result = runner.invoke(app, ["build-plugin", "-o", str(tmp_path)])

    assert result.exit_code == 2, result.output
    assert "could not write" in _flat(result.output)


def test_prune_empty_dirs_is_a_no_op_on_a_missing_root(tmp_path: Path) -> None:
    _prune_empty_dirs(tmp_path / PLUGIN_ROOT)
    assert not (tmp_path / PLUGIN_ROOT).exists()


def test_help_lists_build_plugin() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "build-plugin" in result.output

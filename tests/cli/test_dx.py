from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli.dx import _unified_diff, app
from protean.dx import ApplyResult, ApplyStatus
from protean.dx.pack import PACK_VERSION
from protean.dx.renderers import REQUIRED_TARGETS

# The dx commands are pure filesystem work and never load a domain.
pytestmark = pytest.mark.no_test_domain

runner = CliRunner()


def _install(project: Path) -> None:
    result = runner.invoke(app, ["install", "-p", str(project)])
    assert result.exit_code == 0, result.output


def _install_baseline(project: Path) -> None:
    """Write only the required baseline, ``AGENTS.md`` and ``CLAUDE.md``.

    ``protean new`` writes this same set through the same renderers, so the
    result matches a freshly scaffolded project without running ``new``.
    """
    from protean.dx import apply_managed_file, pack
    from protean.dx.renderers import baseline_managed_files

    # Read the version off the module at call time, not the name bound at import,
    # so a test that monkeypatches ``protean.dx.pack.PACK_VERSION`` stamps the
    # baseline with the patched version.
    for managed_file in baseline_managed_files(pack.PACK_VERSION):
        apply_managed_file(project, managed_file)


def _state_file(project: Path) -> Path:
    return project / ".protean" / "dx-state.json"


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code == 2


def test_help_lists_the_verbs() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for verb in ("install", "refresh", "diff", "check"):
        assert verb in result.output


def test_install_writes_both_files_and_state(tmp_path: Path) -> None:
    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "created" in result.output

    agents = tmp_path / "AGENTS.md"
    claude = tmp_path / "CLAUDE.md"
    assert agents.exists()
    assert claude.exists()
    assert _state_file(tmp_path).exists()

    agents_text = agents.read_text(encoding="utf-8")
    assert "<!-- PROTEAN:BEGIN protean -->" in agents_text
    assert "<!-- PROTEAN:END protean -->" in agents_text
    assert PACK_VERSION in agents_text
    assert "## Do not break these rules" in agents_text

    claude_text = claude.read_text(encoding="utf-8")
    assert claude_text == (
        "<!-- PROTEAN:BEGIN protean -->\n@AGENTS.md\n<!-- PROTEAN:END protean -->\n"
    )


def test_install_writes_mcp_json_with_the_registration(tmp_path: Path) -> None:
    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    mcp = tmp_path / ".mcp.json"
    assert mcp.exists()
    data = json.loads(mcp.read_text(encoding="utf-8"))
    assert data == {"mcpServers": {"protean": {"command": "protean", "args": ["mcp"]}}}


def test_install_preserves_other_servers_in_mcp_json(tmp_path: Path) -> None:
    mcp = tmp_path / ".mcp.json"
    mcp.write_text(
        json.dumps({"mcpServers": {"other": {"command": "run-other"}}}) + "\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    data = json.loads(mcp.read_text(encoding="utf-8"))
    assert data["mcpServers"]["other"] == {"command": "run-other"}
    assert data["mcpServers"]["protean"] == {"command": "protean", "args": ["mcp"]}


def test_install_is_idempotent(tmp_path: Path) -> None:
    _install(tmp_path)
    first = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "already up to date" in result.output
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == first


def test_install_defaults_to_the_current_directory(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["install"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "AGENTS.md").exists()


def test_refresh_creates_when_missing(tmp_path: Path) -> None:
    # Refresh runs the same idempotent apply as install.
    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    # The required baseline is always in scope, even on an empty directory.
    assert (tmp_path / "AGENTS.md").exists()
    # Refresh never opts a project into an optional file it does not have.
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert not (tmp_path / rel).exists()


def test_refresh_keeps_a_baseline_only_project_baseline_only(
    tmp_path: Path, monkeypatch
) -> None:
    """Follow the documented upgrade flow: a refresh after a version bump."""
    # A project from ``protean new`` has only the baseline. ``.mcp.json`` and
    # the per-editor files stay ``install`` choices.
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    _install_baseline(tmp_path)

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    agents = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "9.9.10" in agents
    assert "9.9.9" not in agents
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert not (tmp_path / rel).exists(), f"refresh must not create {rel}"
    flat = " ".join(result.output.split())
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert rel not in flat, flat
    # Check verifies the same scope, so the project still passes it.
    check = runner.invoke(app, ["check", "-p", str(tmp_path)])
    assert check.exit_code == 0, check.output


def test_refresh_updates_every_installed_target(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    # ``install`` records all six targets in state, so refresh keeps all six in scope.
    _install(tmp_path)

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    for rel in (
        "AGENTS.md",
        "CLAUDE.md",
        ".mcp.json",
        _CURSOR_RULE,
        _COPILOT_FILE,
        _OPENCODE_CONFIG,
    ):
        assert rel in flat, f"refresh must report {rel}: {flat}"
    assert "9.9.9" not in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "9.9.9" not in (tmp_path / _CURSOR_RULE).read_text(encoding="utf-8")


def test_refresh_scopes_in_an_optional_file_present_on_disk(tmp_path: Path) -> None:
    _install_baseline(tmp_path)
    # Presence on disk opts a file in to refresh, as it does for ``check``.
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"mcpServers": {}}) + "\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    registered = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert "protean" in registered["mcpServers"]
    for rel in (_CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert not (tmp_path / rel).exists()


def test_refresh_recreates_a_recorded_optional_target_deleted_from_disk(
    tmp_path: Path,
) -> None:
    _install(tmp_path)
    (tmp_path / ".mcp.json").unlink()
    assert not (tmp_path / ".mcp.json").exists()
    # Install recorded the file in state, so refresh keeps it in scope. Refresh
    # recreates a recorded target whose diff is ``CREATE``.

    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    registered = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert "protean" in registered["mcpServers"]
    flat = " ".join(result.output.split())
    assert "created .mcp.json" in flat, flat


def test_refresh_stops_on_a_corrupt_state_file(tmp_path: Path) -> None:
    """Without the state file, refresh cannot tell which optional targets are installed.

    It reports the state file and exits 2, where a guess would write every
    target.
    """
    _install_baseline(tmp_path)
    agents_before = (tmp_path / "AGENTS.md").read_bytes()
    _state_file(tmp_path).write_text("{ not json", encoding="utf-8")

    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert ".protean/dx-state.json" in flat, flat
    # Refresh reads the scope before any write, so it writes nothing here.
    assert (tmp_path / "AGENTS.md").read_bytes() == agents_before
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert not (tmp_path / rel).exists()


def test_refresh_reports_a_refused_optional_target(tmp_path: Path) -> None:
    """Refresh reports a dangling symlink at an optional target as an error.

    Refresh decides scope with the same diff that runs the writer's path checks.
    It reports a target that dx refuses to write through. A skip would treat
    that target as never installed.
    """
    _install_baseline(tmp_path)
    (tmp_path / ".mcp.json").symlink_to(tmp_path / "nowhere.json")

    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert "error .mcp.json" in flat, flat
    assert "symlink" in flat, flat


def test_refresh_rewrites_a_stale_block_and_keeps_user_edits(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    _install(tmp_path)
    agents = tmp_path / "AGENTS.md"
    agents.write_text(
        agents.read_text(encoding="utf-8") + "\n## User notes\nkeep me\n",
        encoding="utf-8",
    )
    assert "9.9.9" in agents.read_text(encoding="utf-8")

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["refresh", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "updated" in result.output
    assert "kept" in result.output
    text = agents.read_text(encoding="utf-8")
    assert "9.9.10" in text
    assert "9.9.9" not in text
    assert "## User notes" in text
    assert "keep me" in text


def test_diff_on_fresh_dir_writes_nothing(tmp_path: Path) -> None:
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "create" in result.output
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / "CLAUDE.md").exists()
    assert not (tmp_path / ".protean").exists()


def test_diff_reports_up_to_date_after_install(tmp_path: Path) -> None:
    _install(tmp_path)
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "up to date" in result.output


def test_diff_shows_a_unified_diff_on_a_fresh_project(tmp_path: Path) -> None:
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "--- AGENTS.md (current)" in result.output
    assert "+++ AGENTS.md (managed)" in result.output
    assert "+# Protean agent guidance" in result.output
    assert "+@AGENTS.md" in result.output
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / "CLAUDE.md").exists()


def test_diff_shows_only_the_changed_line_on_a_stale_block(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    _install(tmp_path)

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "-# Protean agent guidance (9.9.9)" in result.output
    assert "+# Protean agent guidance (9.9.10)" in result.output


def test_diff_prints_no_diff_body_when_up_to_date(tmp_path: Path) -> None:
    _install(tmp_path)
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "up to date" in result.output
    # ``@@`` opens a unified-diff hunk.
    assert "@@" not in result.output


def test_non_directory_path_is_rejected_by_every_verb(tmp_path: Path) -> None:
    a_file = tmp_path / "afile"
    a_file.write_text("x", encoding="utf-8")
    missing = tmp_path / "does-not-exist"

    for bad_path in (a_file, missing):
        for verb in ("install", "refresh", "diff", "check"):
            result = runner.invoke(app, [verb, "-p", str(bad_path)])
            assert result.exit_code == 2, f"{verb} {bad_path}: {result.output}"
            # Flatten whitespace: rich wraps the line at the terminal width, and a
            # long temp path can split the message across a newline in CI.
            assert "not a directory" in " ".join(result.output.split())
    assert not missing.exists()


def test_diff_writes_nothing_on_a_stale_block(tmp_path: Path, monkeypatch) -> None:
    """Diff builds the merged content on the UPDATE path and must not write it."""
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    _install(tmp_path)
    agents_before = (tmp_path / "AGENTS.md").read_bytes()
    state_before = _state_file(tmp_path).read_bytes()

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "update" in result.output
    assert (tmp_path / "AGENTS.md").read_bytes() == agents_before
    assert _state_file(tmp_path).read_bytes() == state_before


def test_check_fails_on_fresh_dir(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "Drift detected" in result.output
    assert not (tmp_path / "AGENTS.md").exists()


def test_check_passes_after_install(tmp_path: Path) -> None:
    _install(tmp_path)
    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "Up to date" in result.output


def test_check_fails_when_the_version_advances(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.9")
    _install(tmp_path)
    agents_before = (tmp_path / "AGENTS.md").read_bytes()
    state_before = _state_file(tmp_path).read_bytes()

    monkeypatch.setattr("protean.dx.pack.PACK_VERSION", "9.9.10")
    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "update" in result.output
    # Each stale line names the region that target's merge mode owns: a block for
    # the Markdown files, the key-path for .mcp.json, which has no block at all.
    # Flatten whitespace: rich wraps the line at the terminal width.
    flat = " ".join(result.output.split())
    assert "update AGENTS.md: the managed block 'protean' is stale" in flat, flat
    assert "update .mcp.json: the managed key 'mcpServers.protean' is stale" in flat, (
        flat
    )
    assert (tmp_path / "AGENTS.md").read_bytes() == agents_before
    assert _state_file(tmp_path).read_bytes() == state_before


def test_check_flags_a_drifted_mcp_json(tmp_path: Path) -> None:
    _install(tmp_path)
    mcp = tmp_path / ".mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {}}) + "\n", encoding="utf-8")

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "Drift detected" in result.output
    assert ".mcp.json" in result.output


def test_check_flags_a_missing_mcp_json(tmp_path: Path) -> None:
    _install(tmp_path)
    (tmp_path / ".mcp.json").unlink()

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    # Check reports the removed file as drift, a pending create.
    assert result.exit_code == 1, result.output
    assert ".mcp.json" in result.output


def test_diff_previews_mcp_json_then_install_no_ops(tmp_path: Path) -> None:
    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert ".mcp.json" in result.output
    assert "+" in result.output  # The new file shows as unified-diff additions.
    assert not (tmp_path / ".mcp.json").exists()

    _install(tmp_path)
    second = runner.invoke(app, ["install", "-p", str(tmp_path)])
    assert second.exit_code == 0, second.output
    assert "created" not in second.output


def test_check_passes_on_baseline_only(tmp_path: Path) -> None:
    _install_baseline(tmp_path)

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "Up to date" in result.output
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert not (tmp_path / rel).exists()


def test_check_ignores_a_never_installed_optional_file(tmp_path: Path) -> None:
    _install_baseline(tmp_path)

    # Check scans only the baseline and the optional targets already installed.
    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert rel not in flat, f"check must not scan the un-installed {rel}: {flat}"


def test_check_scopes_in_an_optional_file_present_on_disk(tmp_path: Path) -> None:
    """A bare hand-written ``.mcp.json`` opts in to check with no state entry.

    The file holds no managed entry, so state records nothing for it. Check
    scopes it in and flags the missing registration.
    """
    _install_baseline(tmp_path)
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"mcpServers": {}}) + "\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "Drift detected" in result.output
    assert ".mcp.json" in result.output
    # The other optional files are absent and unrecorded, so check skips them.
    # An unscoped check would list each as "not installed yet".
    flat = " ".join(result.output.split())
    for rel in (_CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert rel not in flat, f"check must not scan the un-installed {rel}: {flat}"


@pytest.mark.parametrize("required", sorted(REQUIRED_TARGETS))
def test_check_flags_each_required_file_on_its_own(
    tmp_path: Path, required: str
) -> None:
    """Check fails when one required file is missing and the other is present.

    In ``test_check_fails_on_fresh_dir`` both files are absent. Either file
    alone fails the check there. So that test still passes when a target is
    dropped from ``REQUIRED_TARGETS`` by mistake. This test is parametrized
    over that constant, so a target added to the baseline gets this case too.
    """
    _install_baseline(tmp_path)
    (tmp_path / required).unlink()

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    assert "Drift detected" in result.output
    # Flatten whitespace: rich wraps the line at the terminal width.
    flat = " ".join(result.output.split())
    assert f"create {required} is not installed yet" in flat, flat
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert rel not in flat, f"check must not scan the un-installed {rel}: {flat}"


def test_check_scopes_in_a_dangling_symlink_at_an_optional_target(
    tmp_path: Path,
) -> None:
    """Check reports a dangling symlink at an unrecorded optional target as an error.

    A presence probe on ``Path.exists`` would read the symlink as absent. Check
    would then exit 0 over a symlink that dx refuses to write through. Check
    diffs every target and scopes a target out only when the diff says it is
    absent. This way check reaches the refusal and reports it.
    """
    _install_baseline(tmp_path)
    (tmp_path / ".mcp.json").symlink_to(tmp_path / "nowhere.json")

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert "error .mcp.json" in flat, flat
    assert "symlink" in flat, flat


def test_check_reports_an_optional_target_under_a_symlinked_parent(
    tmp_path: Path,
) -> None:
    """Check reports an optional target whose parent directory leaves the project.

    ``.cursor`` points outside the project, so the rule file is absent and is
    not a symlink itself. A presence probe on the final path component would
    skip it and let check exit 0. Install refuses the same target because it
    resolves outside the project root. Check runs the per-file diff first, so it
    reports that refusal.
    """
    _install_baseline(tmp_path)
    outside = tmp_path.parent / "outside-cursor"
    outside.mkdir()
    (tmp_path / ".cursor").symlink_to(outside, target_is_directory=True)

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert f"error {_CURSOR_RULE}" in flat, flat
    assert "outside the project root" in flat, flat


def test_diff_still_previews_all_six_on_baseline_only(tmp_path: Path) -> None:
    """Diff is unscoped: it previews the optional files as pending creates.

    Check ignores the same files (``test_check_passes_on_baseline_only``).
    """
    _install_baseline(tmp_path)

    result = runner.invoke(app, ["diff", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    for rel in (".mcp.json", _CURSOR_RULE, _COPILOT_FILE, _OPENCODE_CONFIG):
        assert rel in result.output, f"diff must still preview {rel}"
    # Flatten whitespace: rich wraps the line at the terminal width.
    assert "not installed yet" in " ".join(result.output.split())


def test_hand_edit_inside_the_block_conflicts(tmp_path: Path) -> None:
    _install(tmp_path)
    agents = tmp_path / "AGENTS.md"
    # Edit the H1 the renderer itself emits inside the block, so the test does not
    # depend on the packaged pack's own headings.
    edited = agents.read_text(encoding="utf-8").replace(
        "# Protean agent guidance", "# Hand edited heading", 1
    )
    agents.write_text(edited, encoding="utf-8")

    check_result = runner.invoke(app, ["check", "-p", str(tmp_path)])
    assert check_result.exit_code == 1, check_result.output
    assert "conflict" in check_result.output
    # Re-installing does not fix a conflict, so check tells the user to resolve
    # it first. Flatten whitespace: rich wraps the line at the terminal width.
    assert "Resolve the conflicts" in " ".join(check_result.output.split())

    install_result = runner.invoke(app, ["install", "-p", str(tmp_path)])
    assert install_result.exit_code == 1, install_result.output
    assert "conflict" in install_result.output
    assert agents.read_text(encoding="utf-8") == edited
    # A conflict on one file does not stop the others: CLAUDE.md still applied.
    assert "CLAUDE.md" in install_result.output


def test_mcp_json_conflict_names_the_key_path_not_a_block(tmp_path: Path) -> None:
    """A ``.mcp.json`` conflict names the key ``mcpServers.protean``.

    The JSON target has no marked block. A block name in the message would send
    the user to look for a Markdown region in a JSON file.
    """
    _install(tmp_path)
    mcp = tmp_path / ".mcp.json"
    data = json.loads(mcp.read_text(encoding="utf-8"))
    # A hand edit inside Protean's own entry: the managed key now differs from
    # both what the writer wrote and what the render wants.
    data["mcpServers"]["protean"] = {"command": "my-own-protean"}
    mcp.write_text(json.dumps(data) + "\n", encoding="utf-8")

    for verb in ("check", "install"):
        result = runner.invoke(app, [verb, "-p", str(tmp_path)])
        assert result.exit_code == 1, f"{verb}: {result.output}"
        # Flatten whitespace: rich wraps the line at the terminal width.
        flat = " ".join(result.output.split())
        assert "the managed key 'mcpServers.protean'" in flat, flat
        assert "managed block" not in flat, flat

    assert json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]["protean"] == {
        "command": "my-own-protean"
    }


def test_edits_outside_the_managed_keys_are_reported_as_keys(tmp_path: Path) -> None:
    _install(tmp_path)
    mcp = tmp_path / ".mcp.json"
    data = json.loads(mcp.read_text(encoding="utf-8"))
    data["mcpServers"]["other"] = {"command": "run-other"}
    mcp.write_text(json.dumps(data) + "\n", encoding="utf-8")

    check_result = runner.invoke(app, ["check", "-p", str(tmp_path)])
    assert check_result.exit_code == 0, check_result.output
    assert "edited outside the managed keys" in " ".join(check_result.output.split())

    install_result = runner.invoke(app, ["install", "-p", str(tmp_path)])
    assert install_result.exit_code == 0, install_result.output
    flat = " ".join(install_result.output.split())
    assert "your edits outside the managed keys were kept" in flat, flat
    assert json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]["other"] == {
        "command": "run-other"
    }


def test_edits_around_the_block_are_kept(tmp_path: Path) -> None:
    _install(tmp_path)
    claude = tmp_path / "CLAUDE.md"
    claude.write_text(
        claude.read_text(encoding="utf-8") + "\n## My notes\nhello\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "kept" in result.output
    assert "## My notes" in claude.read_text(encoding="utf-8")


def test_check_notes_edits_around_the_block(tmp_path: Path) -> None:
    _install(tmp_path)
    claude = tmp_path / "CLAUDE.md"
    claude.write_text(
        claude.read_text(encoding="utf-8") + "\nuser line\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    # Flatten whitespace: rich wraps the line at the terminal width.
    assert "edited around the block" in " ".join(result.output.split())


def test_check_names_the_file_for_a_whole_file_target_state_mismatch(
    tmp_path: Path,
) -> None:
    """A whole-file target reads as edited outside the file on a hash mismatch.

    Its state row records a file hash that differs from its slice hash.
    """
    _install(tmp_path)
    state_file = _state_file(tmp_path)
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["entries"][".cursor/rules/protean.mdc"]["file_hash"] = "0" * 64
    state_file.write_text(json.dumps(state), encoding="utf-8")

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert "protean.mdc is up to date (edited outside the file)" in flat, flat


def test_unreadable_target_reports_an_error(tmp_path: Path) -> None:
    # A directory where a file is expected makes the target unreadable.
    (tmp_path / "AGENTS.md").mkdir()

    for verb in ("diff", "check", "install"):
        result = runner.invoke(app, [verb, "-p", str(tmp_path)])
        assert result.exit_code == 2, f"{verb}: {result.output}"
        assert "error" in result.output


def test_diff_body_is_empty_when_the_target_cannot_be_read(tmp_path: Path) -> None:
    """A target that became unreadable after the scan read it shows no diff."""
    (tmp_path / "AGENTS.md").mkdir()
    pending = ApplyResult(
        target="AGENTS.md",
        status=ApplyStatus.UPDATE,
        version=PACK_VERSION,
        slice_hash="0" * 64,
        content="# Protean agent guidance\n",
    )

    assert _unified_diff(tmp_path, pending) == ""


def test_install_refuses_a_preexisting_agents_without_markers(tmp_path: Path) -> None:
    agents = tmp_path / "AGENTS.md"
    original = "# My own AGENTS\n\nHand-written notes.\n"
    agents.write_text(original, encoding="utf-8")

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    assert "error" in result.output
    assert agents.read_text(encoding="utf-8") == original
    # A refusal on one file does not stop the others: CLAUDE.md is still created.
    assert (tmp_path / "CLAUDE.md").exists()


def test_install_error_outranks_conflict(tmp_path: Path) -> None:
    _install(tmp_path)
    # A hand edit inside the managed block makes AGENTS.md conflict.
    agents = tmp_path / "AGENTS.md"
    agents.write_text(
        agents.read_text(encoding="utf-8").replace(
            "# Protean agent guidance", "# Hand edited", 1
        ),
        encoding="utf-8",
    )
    # A directory in place of CLAUDE.md cannot be read, which is an error.
    claude = tmp_path / "CLAUDE.md"
    claude.unlink()
    claude.mkdir()

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    assert "conflict" in result.output
    assert "error" in result.output


def test_corrupt_state_file_fails_loud(tmp_path: Path) -> None:
    """A malformed state file exits 2 with an error that names the state file.

    On a baseline-only project, the scope read of the state file runs first and
    stops the scan before the per-file loop. Without that early read, the loop
    would reach the ``load_state`` call for ``AGENTS.md`` and name
    ``AGENTS.md``. The assertion on the state file, and not ``AGENTS.md``,
    proves that the scan returned early.
    """
    _install_baseline(tmp_path)
    _state_file(tmp_path).write_text("{ not json", encoding="utf-8")

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert "error" in flat, flat
    assert ".protean/dx-state.json" in flat, flat
    assert "AGENTS.md" not in flat, flat


def test_symlinked_state_file_fails_loud(tmp_path: Path) -> None:
    """A symlinked state file takes the ``ManagedFileError`` branch to a clean error.

    The scope read calls ``load_state``. It refuses to follow a symlinked state
    path and raises ``ManagedFileError``. A corrupt file raises ``ValueError``
    instead.
    """
    _install_baseline(tmp_path)
    state = _state_file(tmp_path)
    real = tmp_path / "elsewhere.json"
    real.write_text(state.read_text(encoding="utf-8"), encoding="utf-8")
    state.unlink()
    state.symlink_to(real)

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    flat = " ".join(result.output.split())
    assert "error" in flat, flat
    assert ".protean/dx-state.json" in flat, flat


def test_render_failure_reports_a_clean_error(tmp_path: Path, monkeypatch) -> None:
    def _boom(_version: str) -> tuple:
        raise RuntimeError("pack data missing")

    monkeypatch.setattr("protean.dx.renderers.managed_files", _boom)

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 2, result.output
    assert "error" in result.output
    assert "could not render" in result.output
    # The render fails before install touches any target.
    assert not (tmp_path / "AGENTS.md").exists()


_CURSOR_RULE = ".cursor/rules/protean.mdc"
_COPILOT_FILE = ".github/copilot-instructions.md"
_OPENCODE_CONFIG = "opencode.json"


def test_install_writes_all_six_files(tmp_path: Path) -> None:
    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    for rel in (
        "AGENTS.md",
        "CLAUDE.md",
        ".mcp.json",
        _CURSOR_RULE,
        _COPILOT_FILE,
        _OPENCODE_CONFIG,
    ):
        assert (tmp_path / rel).exists(), f"{rel} was not written"

    cursor = (tmp_path / _CURSOR_RULE).read_text(encoding="utf-8")
    # ``---`` opens the MDC frontmatter.
    assert cursor.startswith("---\n")
    assert 'globs: "**/*.py"' in cursor
    assert PACK_VERSION in cursor
    assert "## Do not break these rules" in cursor

    copilot = (tmp_path / _COPILOT_FILE).read_text(encoding="utf-8")
    assert "<!-- PROTEAN:BEGIN protean -->" in copilot
    assert "## Do not break these rules" in copilot

    # opencode's config carries its own launch shape under mcp.protean.
    opencode = json.loads((tmp_path / _OPENCODE_CONFIG).read_text(encoding="utf-8"))
    assert opencode == {
        "mcp": {
            "protean": {"type": "local", "command": ["protean", "mcp"], "enabled": True}
        }
    }


def test_second_install_is_idempotent_across_all_files(tmp_path: Path) -> None:
    _install(tmp_path)
    before = {
        rel: (tmp_path / rel).read_bytes()
        for rel in (
            "AGENTS.md",
            "CLAUDE.md",
            ".mcp.json",
            _CURSOR_RULE,
            _COPILOT_FILE,
            _OPENCODE_CONFIG,
        )
    }

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "created" not in result.output
    for rel, content in before.items():
        assert (tmp_path / rel).read_bytes() == content, f"{rel} changed on re-install"


def test_check_passes_on_a_fresh_install_of_all_files(tmp_path: Path) -> None:
    _install(tmp_path)
    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "Up to date" in result.output


def test_install_preserves_other_keys_in_opencode_json(tmp_path: Path) -> None:
    opencode = tmp_path / _OPENCODE_CONFIG
    opencode.write_text(
        json.dumps(
            {
                "theme": "dark",
                "mcp": {"other": {"type": "local", "command": ["run-other"]}},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    data = json.loads(opencode.read_text(encoding="utf-8"))
    assert data["theme"] == "dark"
    assert data["mcp"]["other"] == {"type": "local", "command": ["run-other"]}
    assert data["mcp"]["protean"] == {
        "type": "local",
        "command": ["protean", "mcp"],
        "enabled": True,
    }


def test_install_keeps_user_prose_around_the_copilot_block(tmp_path: Path) -> None:
    """Copilot's file is co-owned: the user's own instructions survive a refresh."""
    _install(tmp_path)
    copilot = tmp_path / _COPILOT_FILE
    copilot.write_text(
        "# My Copilot rules\nkeep me\n" + copilot.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["install", "-p", str(tmp_path)])

    assert result.exit_code == 0, result.output
    text = copilot.read_text(encoding="utf-8")
    assert "# My Copilot rules" in text
    assert "keep me" in text
    assert "<!-- PROTEAN:BEGIN protean -->" in text


def test_check_flags_a_drifted_cursor_rule(tmp_path: Path) -> None:
    _install(tmp_path)
    cursor = tmp_path / _CURSOR_RULE
    cursor.write_text(
        cursor.read_text(encoding="utf-8") + "\nHAND EDIT\n", encoding="utf-8"
    )
    edited = cursor.read_text(encoding="utf-8")

    check_result = runner.invoke(app, ["check", "-p", str(tmp_path)])
    assert check_result.exit_code == 1, check_result.output
    flat = " ".join(check_result.output.split())
    assert "conflict" in flat
    assert _CURSOR_RULE in flat, flat
    assert "the whole file" in flat, flat

    install_result = runner.invoke(app, ["install", "-p", str(tmp_path)])
    assert install_result.exit_code == 1, install_result.output
    assert cursor.read_text(encoding="utf-8") == edited


def test_check_flags_a_drifted_copilot_block(tmp_path: Path) -> None:
    _install(tmp_path)
    copilot = tmp_path / _COPILOT_FILE
    copilot.write_text(
        copilot.read_text(encoding="utf-8").replace(
            "# Protean agent guidance", "# Hand edited heading", 1
        ),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    flat = " ".join(result.output.split())
    assert "conflict" in flat
    assert _COPILOT_FILE in flat
    assert "the managed block 'protean'" in flat, flat
    assert "the whole file" not in flat, flat


def test_check_flags_a_drifted_opencode_config(tmp_path: Path) -> None:
    _install(tmp_path)
    opencode = tmp_path / _OPENCODE_CONFIG
    data = json.loads(opencode.read_text(encoding="utf-8"))
    data["mcp"]["protean"] = {"type": "local", "command": ["my-own"]}
    opencode.write_text(json.dumps(data) + "\n", encoding="utf-8")

    result = runner.invoke(app, ["check", "-p", str(tmp_path)])

    assert result.exit_code == 1, result.output
    flat = " ".join(result.output.split())
    assert "the managed key 'mcp.protean'" in flat, flat
    assert "managed block" not in flat, flat

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from protean.dx.managed_files import (
    STATE_VERSION,
    ApplyStatus,
    FileStateEntry,
    ManagedBlock,
    ManagedFileConflict,
    ManagedFileError,
    ManagedFileState,
    ManagedJsonKeys,
    ManagedWholeFile,
    MergeMode,
    _merge_json,
    apply_managed_file,
    diff_managed_file,
    load_state,
)

# The writer works on the filesystem only and never touches a domain, so the
# tests skip the per-test setup of the autouse ``test_domain`` fixture.
pytestmark = pytest.mark.no_test_domain


def block(target: str, version: str, body: str) -> ManagedBlock:
    return ManagedBlock(
        target=target,
        version=version,
        block_id="protean",
        body=body,
        comment_prefix="<!-- ",
        comment_suffix=" -->",
    )


def json_keys(
    target: str, version: str, data: dict, path: tuple[str, ...] = ()
) -> ManagedJsonKeys:
    return ManagedJsonKeys(target=target, version=version, data=data, path=path)


def whole(target: str, version: str, body: str) -> ManagedWholeFile:
    return ManagedWholeFile(target=target, version=version, body=body)


def state_path(root: Path) -> Path:
    return root / ".protean" / "dx-state.json"


def test_create_writes_block_and_state_then_rerun_is_no_op(tmp_path: Path) -> None:
    result = apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 block"))

    assert result.status is ApplyStatus.CREATE
    target = tmp_path / "AGENTS.md"
    assert target.exists()
    content = target.read_text(encoding="utf-8")
    assert content == (
        "<!-- PROTEAN:BEGIN protean -->\nv1 block\n<!-- PROTEAN:END protean -->\n"
    )
    # The hash reads every byte, so the trailing newline counts.
    assert content.endswith("\n")
    assert state_path(tmp_path).exists()

    rerun = apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 block"))
    assert rerun.status is ApplyStatus.NO_CHANGE
    assert target.read_text(encoding="utf-8") == content


def test_update_preserves_user_text_outside_block(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 block"))
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "USER TOP\n" + target.read_text(encoding="utf-8") + "USER BOTTOM\n",
        encoding="utf-8",
    )

    result = apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2 block"))

    assert result.status is ApplyStatus.UPDATE
    updated = target.read_text(encoding="utf-8")
    assert updated == (
        "USER TOP\n"
        "<!-- PROTEAN:BEGIN protean -->\nv2 block\n<!-- PROTEAN:END protean -->\n"
        "USER BOTTOM\n"
    )


def test_edit_outside_block_still_updates_and_is_reported(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 block"))
    target = tmp_path / "AGENTS.md"
    target.write_text(
        target.read_text(encoding="utf-8") + "EXTRA USER LINE\n", encoding="utf-8"
    )

    result = apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2 block"))

    assert result.status is ApplyStatus.UPDATE
    assert result.outside_modified is True
    updated = target.read_text(encoding="utf-8")
    assert "v2 block" in updated
    assert "v1 block" not in updated
    assert updated.endswith("EXTRA USER LINE\n")


def test_conflict_on_user_edit_inside_block_writes_nothing(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 block"))
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "<!-- PROTEAN:BEGIN protean -->\nhacked by user\n"
        "<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )
    before = target.read_text(encoding="utf-8")
    state_before = state_path(tmp_path).read_text(encoding="utf-8")

    proj = block("AGENTS.md", "2", "v2 block")
    diff = diff_managed_file(tmp_path, proj)
    assert diff.status is ApplyStatus.CONFLICT
    assert diff.content is None
    # The edit is inside the block, so the drift is not "outside".
    assert diff.outside_modified is False

    with pytest.raises(ManagedFileConflict) as excinfo:
        apply_managed_file(tmp_path, proj)
    assert excinfo.value.target == "AGENTS.md"
    assert "protean" in excinfo.value.managed

    assert target.read_text(encoding="utf-8") == before
    assert state_path(tmp_path).read_text(encoding="utf-8") == state_before


def test_user_edit_equal_to_new_content_is_not_a_conflict(tmp_path: Path) -> None:
    """The block body already matches the new render, so no data is lost."""
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "A"))
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "<!-- PROTEAN:BEGIN protean -->\nB\n<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )

    result = apply_managed_file(tmp_path, block("AGENTS.md", "2", "B"))

    assert result.status is ApplyStatus.UPDATE
    assert (
        target.read_text(encoding="utf-8")
        == "<!-- PROTEAN:BEGIN protean -->\nB\n<!-- PROTEAN:END protean -->\n"
    )
    # The state file advanced to the new version, so a further re-run is a no-op.
    assert apply_managed_file(tmp_path, block("AGENTS.md", "2", "B")).status is (
        ApplyStatus.NO_CHANGE
    )


def test_empty_body_round_trips_and_reruns_as_a_no_op(tmp_path: Path) -> None:
    managed = block("AGENTS.md", "1", "")
    assert apply_managed_file(tmp_path, managed).status is ApplyStatus.CREATE
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == (
        "<!-- PROTEAN:BEGIN protean -->\n\n<!-- PROTEAN:END protean -->\n"
    )
    assert apply_managed_file(tmp_path, managed).status is ApplyStatus.NO_CHANGE


def test_hand_written_adjacent_markers_read_as_an_empty_block(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text(
        "<!-- PROTEAN:BEGIN protean -->\n<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )
    result = diff_managed_file(tmp_path, block("AGENTS.md", "1", "Framework guidance."))
    # An empty on-disk block matches neither the state file (there is none) nor the
    # new body.
    assert result.status is ApplyStatus.CONFLICT


def test_missing_end_marker_raises_and_does_not_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "AGENTS.md"
    original = "<!-- PROTEAN:BEGIN protean -->\nbody with no end\n"
    target.write_text(original, encoding="utf-8")

    with pytest.raises(ManagedFileError, match="missing its marker"):
        apply_managed_file(tmp_path, block("AGENTS.md", "1", "new"))
    assert target.read_text(encoding="utf-8") == original


def test_no_markers_raises(tmp_path: Path) -> None:
    target = tmp_path / "AGENTS.md"
    target.write_text("just some prose, no markers\n", encoding="utf-8")

    with pytest.raises(ManagedFileError, match="missing its marker"):
        diff_managed_file(tmp_path, block("AGENTS.md", "1", "new"))


def test_duplicate_begin_markers_raise(tmp_path: Path) -> None:
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "<!-- PROTEAN:BEGIN protean -->\na\n<!-- PROTEAN:END protean -->\n"
        "<!-- PROTEAN:BEGIN protean -->\nb\n<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )
    with pytest.raises(ManagedFileError, match="copies of the marker"):
        diff_managed_file(tmp_path, block("AGENTS.md", "1", "new"))


def test_reversed_markers_raise(tmp_path: Path) -> None:
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "<!-- PROTEAN:END protean -->\nbody\n<!-- PROTEAN:BEGIN protean -->\n",
        encoding="utf-8",
    )
    with pytest.raises(ManagedFileError, match="end marker before"):
        diff_managed_file(tmp_path, block("AGENTS.md", "1", "new"))


def test_prefix_block_id_does_not_false_match(tmp_path: Path) -> None:
    """With an empty comment suffix, ``protean`` is a substring of ``protean-extra``."""
    target = tmp_path / "config.ini"
    target.write_text(
        "# PROTEAN:BEGIN protean-extra\nother tool block\n# PROTEAN:END protean-extra\n",
        encoding="utf-8",
    )
    proj = ManagedBlock(
        target="config.ini",
        version="1",
        block_id="protean",
        body="framework block",
        comment_prefix="# ",
    )
    # Markers match whole lines only, so the writer never reads the
    # ``protean-extra`` block as the ``protean`` block.
    with pytest.raises(ManagedFileError, match="missing its marker"):
        diff_managed_file(tmp_path, proj)
    assert target.read_text(encoding="utf-8") == (
        "# PROTEAN:BEGIN protean-extra\nother tool block\n# PROTEAN:END protean-extra\n"
    )


def test_prefix_block_id_updates_only_its_own_block(tmp_path: Path) -> None:
    v1 = ManagedBlock(
        target="config.ini",
        version="1",
        block_id="protean",
        body="framework v1",
        comment_prefix="# ",
    )
    apply_managed_file(tmp_path, v1)
    target = tmp_path / "config.ini"
    # A second tool appends its own block whose id starts with "protean".
    target.write_text(
        target.read_text(encoding="utf-8")
        + "# PROTEAN:BEGIN protean-extra\nother tool block\n"
        "# PROTEAN:END protean-extra\n",
        encoding="utf-8",
    )

    v2 = ManagedBlock(
        target="config.ini",
        version="2",
        block_id="protean",
        body="framework v2",
        comment_prefix="# ",
    )
    merged = diff_managed_file(tmp_path, v2)
    assert merged.status is ApplyStatus.UPDATE
    assert merged.content == (
        "# PROTEAN:BEGIN protean\nframework v2\n# PROTEAN:END protean\n"
        "# PROTEAN:BEGIN protean-extra\nother tool block\n# PROTEAN:END protean-extra\n"
    )


def test_body_containing_a_marker_line_is_rejected() -> None:
    """The writer would parse a body line identical to a marker as a block boundary."""
    with pytest.raises(ValueError, match="identical to a block marker"):
        ManagedBlock(
            target="config.ini",
            version="1",
            block_id="protean",
            body="# PROTEAN:END protean",
            comment_prefix="# ",
        )


def test_non_utf8_target_raises_managed_file_error(tmp_path: Path) -> None:
    target = tmp_path / "AGENTS.md"
    target.write_bytes(b"\xff\xfe not utf-8 at all")
    with pytest.raises(ManagedFileError, match="not valid utf-8"):
        diff_managed_file(tmp_path, block("AGENTS.md", "1", "new"))


def test_unreadable_target_surfaces_as_managed_file_error(tmp_path: Path) -> None:
    """The test uses a directory at the target to cause an OS-level read failure.

    ``Path.read_text`` raises ``IsADirectoryError``, an ``OSError``, on a directory.
    """
    (tmp_path / "AGENTS.md").mkdir()
    proj = block("AGENTS.md", "1", "framework block")

    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError, match="Could not read"):
            call(tmp_path, proj)


def test_create_write_failure_surfaces_as_managed_file_error(tmp_path: Path) -> None:
    """``apply_plan`` raises ``ApplyError`` when the project root is not a directory.

    ``apply_managed_file`` wraps it, so a caller handles one exception family.
    """
    missing_root = tmp_path / "does-not-exist"
    with pytest.raises(ManagedFileError, match="Could not write"):
        apply_managed_file(missing_root, block("AGENTS.md", "1", "framework block"))


def test_update_write_failure_leaves_the_state_on_the_prior_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    state_before = state_path(tmp_path).read_text(encoding="utf-8")

    def fail_write(path: Path, content: str) -> None:
        # The state file is written through the same helper, so a state write
        # attempted first must fail the test here.
        assert path.name == "AGENTS.md"
        raise OSError("disk full")

    monkeypatch.setattr("protean.dx.managed_files._atomic_write", fail_write)
    with pytest.raises(ManagedFileError, match="Could not write"):
        apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2"))

    assert state_path(tmp_path).read_text(encoding="utf-8") == state_before


def test_hash_mode_uses_comment_syntax_config(tmp_path: Path) -> None:
    """A ``#``-comment config target applies and re-applies idempotently."""
    proj = ManagedBlock(
        target="config.ini",
        version="1",
        block_id="protean",
        body="key = value",
        comment_prefix="# ",
    )
    result = apply_managed_file(tmp_path, proj)
    assert result.status is ApplyStatus.CREATE
    assert (tmp_path / "config.ini").read_text(encoding="utf-8") == (
        "# PROTEAN:BEGIN protean\nkey = value\n# PROTEAN:END protean\n"
    )


def test_version_bump_with_identical_body_updates_and_advances_state(
    tmp_path: Path,
) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "same body"))

    result = apply_managed_file(tmp_path, block("AGENTS.md", "2", "same body"))
    assert result.status is ApplyStatus.UPDATE

    rerun = apply_managed_file(tmp_path, block("AGENTS.md", "2", "same body"))
    assert rerun.status is ApplyStatus.NO_CHANGE


def test_no_change_leaves_the_state_file_untouched(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "block"))
    state_before = state_path(tmp_path).read_text(encoding="utf-8")

    result = apply_managed_file(tmp_path, block("AGENTS.md", "1", "block"))
    assert result.status is ApplyStatus.NO_CHANGE
    assert state_path(tmp_path).read_text(encoding="utf-8") == state_before


def test_outside_modified_flags_only_edits_around_the_block(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("OUT.md", "1", "v1"))
    out = tmp_path / "OUT.md"
    out.write_text("HEADER\n" + out.read_text(encoding="utf-8"), encoding="utf-8")
    around = diff_managed_file(tmp_path, block("OUT.md", "2", "v2"))
    assert around.status is ApplyStatus.UPDATE
    assert around.outside_modified is True

    apply_managed_file(tmp_path, block("IN.md", "1", "v1"))
    inside = tmp_path / "IN.md"
    inside.write_text(
        "<!-- PROTEAN:BEGIN protean -->\nhand edit\n<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )
    within = diff_managed_file(tmp_path, block("IN.md", "1", "v1"))
    assert within.outside_modified is False


def test_preexisting_file_without_state_entry_conflicts(tmp_path: Path) -> None:
    """With no state entry, the writer cannot prove that it wrote the content on disk."""
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "<!-- PROTEAN:BEGIN protean -->\nhand written\n<!-- PROTEAN:END protean -->\n",
        encoding="utf-8",
    )
    proj = block("AGENTS.md", "1", "framework block")

    assert diff_managed_file(tmp_path, proj).status is ApplyStatus.CONFLICT
    with pytest.raises(ManagedFileConflict):
        apply_managed_file(tmp_path, proj)
    assert target.read_text(encoding="utf-8") == (
        "<!-- PROTEAN:BEGIN protean -->\nhand written\n<!-- PROTEAN:END protean -->\n"
    )


def test_apply_leaves_no_temp_sibling(tmp_path: Path) -> None:
    # The two applies cover the create, the state write and the in-place update.
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2"))
    assert list(tmp_path.rglob("*.dx-tmp")) == []


def test_apply_does_not_clobber_an_existing_dx_tmp_sibling(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    # The writer names its temp file with the ``AGENTS.md.`` prefix and the
    # ``.dx-tmp`` suffix, so this name matches the temp file pattern.
    bystander = tmp_path / "AGENTS.md.dx-tmp"
    bystander.write_text("someone else's file", encoding="utf-8")

    apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2"))

    assert bystander.read_text(encoding="utf-8") == "someone else's file"
    assert "v2" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")


def test_apply_preserves_the_target_file_mode(tmp_path: Path) -> None:
    """The temp file is created at 0600, and the update must not give the target that mode."""
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    target = tmp_path / "AGENTS.md"
    target.chmod(0o640)

    apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2"))

    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_create_respects_the_process_umask(tmp_path: Path) -> None:
    old = os.umask(0o077)
    try:
        apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    finally:
        os.umask(old)

    # ``mkstemp`` creates at 0600. A forced 0644 would give every user read access
    # and override the 0077 umask.
    assert stat.S_IMODE((tmp_path / "AGENTS.md").stat().st_mode) == 0o600
    assert (
        stat.S_IMODE((tmp_path / ".protean" / "dx-state.json").stat().st_mode) == 0o600
    )


def test_whole_file_create_writes_the_body_then_rerun_is_no_op(
    tmp_path: Path,
) -> None:
    managed = whole("rules.mdc", "1", "---\nk: v\n---\nbody v1\n")
    result = apply_managed_file(tmp_path, managed)

    assert result.status is ApplyStatus.CREATE
    target = tmp_path / "rules.mdc"
    assert target.read_text(encoding="utf-8") == "---\nk: v\n---\nbody v1\n"
    # The whole file is the managed slice, so the two hashes match.
    assert result.slice_hash == result.file_hash

    rerun = apply_managed_file(tmp_path, managed)
    assert rerun.status is ApplyStatus.NO_CHANGE
    assert target.read_text(encoding="utf-8") == "---\nk: v\n---\nbody v1\n"


def test_whole_file_update_rewrites_the_file_when_the_version_advances(
    tmp_path: Path,
) -> None:
    apply_managed_file(tmp_path, whole("rules.mdc", "1", "---\nk: v\n---\nbody v1\n"))

    result = apply_managed_file(
        tmp_path, whole("rules.mdc", "2", "---\nk: v\n---\nbody v2\n")
    )

    assert result.status is ApplyStatus.UPDATE
    assert (tmp_path / "rules.mdc").read_text(encoding="utf-8") == (
        "---\nk: v\n---\nbody v2\n"
    )


def test_whole_file_version_bump_alone_is_an_update(tmp_path: Path) -> None:
    body = "---\nk: v\n---\nbody\n"
    apply_managed_file(tmp_path, whole("rules.mdc", "1", body))

    result = apply_managed_file(tmp_path, whole("rules.mdc", "2", body))

    assert result.status is ApplyStatus.UPDATE
    assert (tmp_path / "rules.mdc").read_text(encoding="utf-8") == body
    state = json.loads(state_path(tmp_path).read_text(encoding="utf-8"))
    assert state["entries"]["rules.mdc"]["version"] == "2"


def test_whole_file_conflict_on_any_hand_edit_writes_nothing(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, whole("rules.mdc", "1", "---\nk: v\n---\nbody v1\n"))
    target = tmp_path / "rules.mdc"
    target.write_text("---\nk: v\n---\nbody v1\nUSER EDIT\n", encoding="utf-8")
    before = target.read_text(encoding="utf-8")
    state_before = state_path(tmp_path).read_text(encoding="utf-8")

    managed = whole("rules.mdc", "2", "---\nk: v\n---\nbody v2\n")
    diff = diff_managed_file(tmp_path, managed)
    assert diff.status is ApplyStatus.CONFLICT
    assert diff.content is None
    assert diff.outside_modified is False

    with pytest.raises(ManagedFileConflict) as excinfo:
        apply_managed_file(tmp_path, managed)
    assert excinfo.value.target == "rules.mdc"
    assert excinfo.value.managed == "the whole file"

    assert target.read_text(encoding="utf-8") == before
    assert state_path(tmp_path).read_text(encoding="utf-8") == state_before


def test_whole_file_over_a_preexisting_unmanaged_file_is_a_conflict(
    tmp_path: Path,
) -> None:
    target = tmp_path / "rules.mdc"
    target.write_text("hand-written by the user\n", encoding="utf-8")

    managed = whole("rules.mdc", "1", "---\nk: v\n---\nbody v1\n")
    assert diff_managed_file(tmp_path, managed).status is ApplyStatus.CONFLICT
    with pytest.raises(ManagedFileConflict):
        apply_managed_file(tmp_path, managed)
    assert target.read_text(encoding="utf-8") == "hand-written by the user\n"


def test_whole_file_leaves_a_sibling_file_alone(tmp_path: Path) -> None:
    sibling = tmp_path / "other.txt"
    sibling.write_text("unrelated\n", encoding="utf-8")

    apply_managed_file(tmp_path, whole("rules.mdc", "1", "---\nk: v\n---\nbody v1\n"))

    assert sibling.read_text(encoding="utf-8") == "unrelated\n"


def test_whole_file_reports_the_whole_file_mode() -> None:
    assert whole("rules.mdc", "1", "body\n").mode is MergeMode.WHOLE_FILE


def test_whole_file_rejects_an_empty_body() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        whole("rules.mdc", "1", "")


def test_json_merge_updates_managed_keys_and_preserves_the_rest(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, json_keys(".mcp.json", "1", {"servers": {"a": 1}}))
    target = tmp_path / ".mcp.json"
    disk = json.loads(target.read_text(encoding="utf-8"))
    disk["userKey"] = {"keep": ["me"]}
    target.write_text(json.dumps(disk, indent=2) + "\n", encoding="utf-8")

    result = apply_managed_file(
        tmp_path, json_keys(".mcp.json", "2", {"servers": {"a": 2}})
    )

    assert result.status is ApplyStatus.UPDATE
    merged = json.loads(target.read_text(encoding="utf-8"))
    assert merged["servers"] == {"a": 2}
    assert merged["userKey"] == {"keep": ["me"]}


def test_json_create_then_rerun_is_no_op(tmp_path: Path) -> None:
    result = apply_managed_file(
        tmp_path, json_keys(".mcp.json", "1", {"servers": {"a": 1}})
    )
    assert result.status is ApplyStatus.CREATE
    content = (tmp_path / ".mcp.json").read_text(encoding="utf-8")
    assert content.endswith("\n")

    rerun = apply_managed_file(
        tmp_path, json_keys(".mcp.json", "1", {"servers": {"a": 1}})
    )
    assert rerun.status is ApplyStatus.NO_CHANGE


def test_json_conflict_on_hand_edited_managed_key(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, json_keys(".mcp.json", "1", {"servers": {"a": 1}}))
    target = tmp_path / ".mcp.json"
    target.write_text(json.dumps({"servers": {"a": 99}}) + "\n", encoding="utf-8")
    before = target.read_text(encoding="utf-8")

    state_before = state_path(tmp_path).read_text(encoding="utf-8")

    proj = json_keys(".mcp.json", "2", {"servers": {"a": 2}})
    assert diff_managed_file(tmp_path, proj).status is ApplyStatus.CONFLICT
    with pytest.raises(ManagedFileConflict) as excinfo:
        apply_managed_file(tmp_path, proj)
    assert excinfo.value.managed == "servers"
    assert "servers" in str(excinfo.value)
    assert "block" not in str(excinfo.value)
    assert target.read_text(encoding="utf-8") == before
    assert state_path(tmp_path).read_text(encoding="utf-8") == state_before


def test_json_missing_key_is_distinct_from_a_null_key(tmp_path: Path) -> None:
    """``disk.get(key)`` returns ``None`` for a missing key and for a null one.

    If the writer hashed the values alone, it would report NO_CHANGE after a user
    deletes a null managed key. The writer's hash of the managed keys also
    records which keys are present.
    """
    proj = json_keys(".mcp.json", "1", {"x": None})
    apply_managed_file(tmp_path, proj)
    target = tmp_path / ".mcp.json"
    target.write_text("{}\n", encoding="utf-8")

    assert diff_managed_file(tmp_path, proj).status is ApplyStatus.CONFLICT


def test_json_non_object_target_raises(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text("[1, 2, 3]\n", encoding="utf-8")
    with pytest.raises(ManagedFileError, match="must be a JSON object"):
        diff_managed_file(tmp_path, json_keys(".mcp.json", "1", {"servers": {}}))


def test_json_invalid_target_raises(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text("{ not valid json", encoding="utf-8")
    with pytest.raises(ManagedFileError, match="is not valid JSON"):
        diff_managed_file(tmp_path, json_keys(".mcp.json", "1", {"servers": {}}))
    assert target.read_text(encoding="utf-8") == "{ not valid json"


def test_non_serializable_json_data_is_rejected() -> None:
    with pytest.raises(ValueError, match="JSON-serializable"):
        ManagedJsonKeys(target=".mcp.json", version="1", data={"servers": {1, 2}})


def test_non_string_managed_key_is_rejected() -> None:
    """``json.dumps`` would coerce ``1`` to ``"1"``, so the constructor rejects it."""
    with pytest.raises(ValueError, match="string keys"):
        ManagedJsonKeys(target=".mcp.json", version="1", data={1: "a"})


def test_non_string_nested_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="string keys"):
        ManagedJsonKeys(
            target=".mcp.json", version="1", data={"servers": {"a": {2: "b"}}}
        )
    with pytest.raises(ValueError, match="string keys"):
        ManagedJsonKeys(
            target=".mcp.json", version="1", data={"servers": [{None: "b"}]}
        )


def test_string_keyed_nesting_is_accepted(tmp_path: Path) -> None:
    data = {"servers": [{"name": "a"}, {"name": "b", "env": {"KEY": "v"}}]}
    apply_managed_file(tmp_path, json_keys(".mcp.json", "1", data))
    assert json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8")) == data


def _mcp(target: str, version: str, value: dict) -> ManagedJsonKeys:
    return json_keys(target, version, {"protean": value}, path=("mcpServers",))


def test_json_keypath_merge_preserves_siblings_and_top_level(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}, "topKey": 1}) + "\n",
        encoding="utf-8",
    )

    result = apply_managed_file(
        tmp_path, _mcp(".mcp.json", "1", {"command": "protean", "args": ["mcp"]})
    )

    assert result.status is ApplyStatus.UPDATE
    merged = json.loads(target.read_text(encoding="utf-8"))
    assert merged["mcpServers"]["protean"] == {"command": "protean", "args": ["mcp"]}
    assert merged["mcpServers"]["other"] == {"command": "x"}
    assert merged["topKey"] == 1


def test_json_keypath_first_install_over_existing_file_is_a_safe_add(
    tmp_path: Path,
) -> None:
    """A ``.mcp.json`` with another server and no state takes the managed key as a safe add.

    With no state entry and disk content that differs from the render, the plain
    conflict rule would report CONFLICT. The user's server would then be lost. An
    absent managed key path with no state entry is a safe add.
    """
    target = tmp_path / ".mcp.json"
    target.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}}) + "\n",
        encoding="utf-8",
    )
    assert not state_path(tmp_path).exists()

    proj = _mcp(".mcp.json", "1", {"command": "protean", "args": ["mcp"]})
    assert diff_managed_file(tmp_path, proj).status is ApplyStatus.UPDATE
    apply_managed_file(tmp_path, proj)

    merged = json.loads(target.read_text(encoding="utf-8"))
    assert merged["mcpServers"]["protean"] == {"command": "protean", "args": ["mcp"]}
    assert merged["mcpServers"]["other"] == {"command": "x"}


def test_json_keypath_first_install_creates_the_path_when_absent(
    tmp_path: Path,
) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text(json.dumps({"unrelated": True}) + "\n", encoding="utf-8")

    apply_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))

    merged = json.loads(target.read_text(encoding="utf-8"))
    assert merged["mcpServers"] == {"protean": {"command": "protean"}}
    assert merged["unrelated"] is True


def test_json_keypath_create_then_rerun_is_no_op(tmp_path: Path) -> None:
    proj = _mcp(".mcp.json", "1", {"command": "protean"})
    assert apply_managed_file(tmp_path, proj).status is ApplyStatus.CREATE
    created = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert created == {"mcpServers": {"protean": {"command": "protean"}}}

    assert apply_managed_file(tmp_path, proj).status is ApplyStatus.NO_CHANGE


def test_json_keypath_version_bump_with_identical_content_is_a_safe_update(
    tmp_path: Path,
) -> None:
    apply_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    result = apply_managed_file(
        tmp_path, _mcp(".mcp.json", "2", {"command": "protean"})
    )
    assert result.status is ApplyStatus.UPDATE


def test_json_keypath_hand_edit_of_managed_key_conflicts(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    target = tmp_path / ".mcp.json"
    disk = json.loads(target.read_text(encoding="utf-8"))
    disk["mcpServers"]["protean"] = {"command": "hacked"}
    target.write_text(json.dumps(disk) + "\n", encoding="utf-8")
    before = target.read_text(encoding="utf-8")

    proj = _mcp(".mcp.json", "2", {"command": "protean"})
    assert diff_managed_file(tmp_path, proj).status is ApplyStatus.CONFLICT
    with pytest.raises(ManagedFileConflict) as excinfo:
        apply_managed_file(tmp_path, proj)
    assert excinfo.value.managed == "protean"
    assert target.read_text(encoding="utf-8") == before


def test_json_keypath_sibling_edit_leaves_our_slice_no_change(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    target = tmp_path / ".mcp.json"
    disk = json.loads(target.read_text(encoding="utf-8"))
    disk["mcpServers"]["other"] = {"command": "x"}
    target.write_text(json.dumps(disk, indent=2) + "\n", encoding="utf-8")

    result = diff_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    assert result.status is ApplyStatus.NO_CHANGE
    assert result.outside_modified is True


def test_json_keypath_deleted_managed_key_after_install_conflicts(
    tmp_path: Path,
) -> None:
    """The safe-add path applies only when no state entry exists.

    After the writer records state, an absent managed key is a user deletion.
    """
    apply_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    target = tmp_path / ".mcp.json"
    target.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}}) + "\n",
        encoding="utf-8",
    )

    result = diff_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))
    assert result.status is ApplyStatus.CONFLICT


def test_json_keypath_backward_compatible_with_empty_path(tmp_path: Path) -> None:
    """``path=()`` is exactly the shallow top-level merge, byte for byte."""
    target = tmp_path / ".mcp.json"
    target.write_text(json.dumps({"userKey": 1}) + "\n", encoding="utf-8")

    apply_managed_file(tmp_path, json_keys(".mcp.json", "1", {"servers": {"a": 1}}))

    merged = json.loads(target.read_text(encoding="utf-8"))
    assert merged == {"servers": {"a": 1}, "userKey": 1}


def test_json_keypath_non_object_segment_raises(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    for bad in ('{"mcpServers": "oops"}', '{"mcpServers": [1, 2]}'):
        target.write_text(bad + "\n", encoding="utf-8")
        proj = _mcp(".mcp.json", "1", {"command": "protean"})
        with pytest.raises(ManagedFileError, match="needs it to be a JSON object"):
            diff_managed_file(tmp_path, proj)
        assert target.read_text(encoding="utf-8") == bad + "\n"


def test_merge_json_refuses_a_non_object_segment_directly() -> None:
    """``diff_managed_file`` raises before it reaches ``_merge_json``.

    It walks the JSON on disk first. A direct call covers the merge's own check for
    a non-object path segment.
    """
    managed = ManagedJsonKeys(
        target=".mcp.json",
        version="1",
        data={"protean": {"command": "x"}},
        path=("mcpServers",),
    )
    with pytest.raises(ManagedFileError, match="needs it to be a JSON object"):
        _merge_json({"mcpServers": "oops"}, managed)

    rendered = _merge_json({"mcpServers": {"other": 1}}, managed)
    assert json.loads(rendered) == {
        "mcpServers": {"other": 1, "protean": {"command": "x"}}
    }


def test_json_keypath_does_not_mutate_the_parsed_disk_dict(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    original = {"mcpServers": {"other": {"command": "x"}}}
    target.write_text(json.dumps(original) + "\n", encoding="utf-8")

    proj = _mcp(".mcp.json", "1", {"command": "protean"})
    first = diff_managed_file(tmp_path, proj)
    second = diff_managed_file(tmp_path, proj)
    # Two equal diffs prove that the first diff mutated no shared data.
    assert first.content == second.content
    assert json.loads(first.content)["mcpServers"]["other"] == {"command": "x"}


def test_json_keypath_null_segment_on_disk_conflicts_safely(tmp_path: Path) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text('{"mcpServers": null}\n', encoding="utf-8")
    with pytest.raises(ManagedFileError, match="needs it to be a JSON object"):
        diff_managed_file(tmp_path, _mcp(".mcp.json", "1", {"command": "protean"}))


def test_json_path_segment_empty_or_newline_rejected() -> None:
    with pytest.raises(ValueError, match="non-empty string"):
        ManagedJsonKeys(target=".mcp.json", version="1", data={"a": 1}, path=("",))
    with pytest.raises(ValueError, match="must not contain a newline"):
        ManagedJsonKeys(
            target=".mcp.json", version="1", data={"a": 1}, path=("bad\nkey",)
        )


def test_state_round_trips_through_to_dict_from_dict() -> None:
    state = ManagedFileState().with_entry(
        "AGENTS.md", FileStateEntry(version="1", file_hash="ff", slice_hash="aa")
    )
    assert ManagedFileState.from_dict(state.to_dict()) == state
    assert state.to_dict()["state_version"] == STATE_VERSION


def test_absent_state_file_reads_as_empty(tmp_path: Path) -> None:
    assert load_state(tmp_path) == ManagedFileState()


def test_malformed_state_file_raises_loudly(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_text("{ not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        load_state(tmp_path)


def test_corrupt_state_file_surfaces_as_managed_file_error(tmp_path: Path) -> None:
    """``load_state`` raises ``ValueError`` for a direct caller.

    ``diff_managed_file`` and ``apply_managed_file`` turn it into
    ``ManagedFileError``. A caller that catches ``ManagedFileError`` then still
    sees state-file corruption.
    """
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_text("{ not valid json", encoding="utf-8")

    with pytest.raises(ManagedFileError, match="Invalid JSON"):
        diff_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))
    with pytest.raises(ManagedFileError, match="Invalid JSON"):
        apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1"))


def test_non_utf8_state_file_raises_value_error(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match="not valid utf-8"):
        load_state(tmp_path)


def test_state_entry_missing_a_required_field_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_text(
        json.dumps(
            {
                "state_version": STATE_VERSION,
                "entries": {"AGENTS.md": {"version": "1", "file_hash": "ff"}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="missing required field 'slice_hash'"):
        load_state(tmp_path)


def test_unreadable_state_file_raises_value_error(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    # A directory at the state file path exists, and reading it raises
    # IsADirectoryError, an OSError.
    state_path(tmp_path).mkdir()
    with pytest.raises(ValueError, match="Could not read"):
        load_state(tmp_path)


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="chmod(0o000) does not make a directory unreadable on Windows",
)
@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root reads through a 0o000 directory",
)
def test_state_file_behind_an_unreadable_directory_raises_value_error(
    tmp_path: Path,
) -> None:
    """``Path.exists()`` returns ``False`` when an unreadable directory raises OSError.

    A check with ``exists()`` would report an empty state. Every recorded target
    would then count as never installed, with no error. The read itself is the
    check, so only a missing file reads as absent.
    """
    state_dir = tmp_path / ".protean"
    state_dir.mkdir()
    state_path(tmp_path).write_text(
        json.dumps({"state_version": STATE_VERSION, "entries": {}}), encoding="utf-8"
    )
    state_dir.chmod(0o000)
    try:
        with pytest.raises(ValueError, match="Could not read"):
            load_state(tmp_path)
    finally:
        state_dir.chmod(0o700)


def test_unknown_state_version_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_text(
        json.dumps({"state_version": "999.0", "entries": {}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Unsupported state_version"):
        load_state(tmp_path)


def test_state_entry_with_non_string_hash_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()
    state_path(tmp_path).write_text(
        json.dumps(
            {
                "state_version": STATE_VERSION,
                "entries": {"AGENTS.md": {"version": "1", "file_hash": 5}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="must be a string"):
        load_state(tmp_path)


def test_empty_block_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="block_id"):
        ManagedBlock(
            target="AGENTS.md",
            version="1",
            block_id="",
            body="body",
            comment_prefix="# ",
        )


def test_marker_syntax_carrying_a_newline_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not contain a newline"):
        ManagedBlock(
            target="AGENTS.md",
            version="1",
            block_id="protean",
            body="body",
            comment_prefix="#\n",
        )


def test_empty_json_data_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one managed key"):
        ManagedJsonKeys(target=".mcp.json", version="1", data={})


def test_merge_mode_reflects_the_request_type() -> None:
    assert block("AGENTS.md", "1", "b").mode is MergeMode.BLOCK
    assert json_keys(".mcp.json", "1", {"a": 1}).mode is MergeMode.JSON_KEYS


def test_state_from_dict_rejects_non_mapping_and_bad_entries() -> None:
    with pytest.raises(ValueError, match="must be a mapping"):
        ManagedFileState.from_dict([1, 2, 3])
    with pytest.raises(ValueError, match="'entries' must be an object"):
        ManagedFileState.from_dict({"state_version": STATE_VERSION, "entries": []})
    with pytest.raises(ValueError, match="must be an object"):
        FileStateEntry.from_dict("not-an-object", "AGENTS.md")


def test_hash_stability_ignores_benign_repeats(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "line one\nline two"))
    first = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    result = apply_managed_file(tmp_path, block("AGENTS.md", "1", "line one\nline two"))
    assert result.status is ApplyStatus.NO_CHANGE
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == first


def test_crlf_target_reads_as_no_change(tmp_path: Path) -> None:
    """Reads go through text mode, so a CRLF line ending becomes LF before hashing.

    The slice of a CRLF checkout still matches what the state file recorded.
    """
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "line one\nline two"))
    target = tmp_path / "AGENTS.md"
    # Normalize to LF first so the conversion is exact whatever the create path
    # wrote: an already-CRLF file would otherwise double to "\r\r\n".
    target.write_bytes(
        target.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    )

    result = diff_managed_file(tmp_path, block("AGENTS.md", "1", "line one\nline two"))

    assert result.status is ApplyStatus.NO_CHANGE
    assert result.outside_modified is False


def test_update_keeps_a_crlf_target_in_crlf(tmp_path: Path) -> None:
    """The writer renders LF, and an untranslated write would change every line ending.

    The block merge keeps every line outside the managed block unchanged.
    """
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 body"))
    target = tmp_path / "AGENTS.md"
    # Normalize to LF first so an already-CRLF create path does not double to
    # "\r\r\n" and invalidate the CRLF-preservation check below.
    crlf = target.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    target.write_bytes(crlf + b"user tail\r\n")

    assert apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2 body")).status is (
        ApplyStatus.UPDATE
    )

    raw = target.read_bytes()
    assert b"v2 body" in raw and b"user tail" in raw
    # Every LF is still part of a CRLF pair: no line ending was rewritten.
    assert raw.count(b"\n") == raw.count(b"\r\n")


def test_update_keeps_an_lf_target_in_lf(tmp_path: Path) -> None:
    apply_managed_file(tmp_path, block("AGENTS.md", "1", "v1 body"))
    target = tmp_path / "AGENTS.md"
    # Force the created file to LF first so the update is what's under test, not
    # whatever line ending the create path happened to write on this platform.
    target.write_bytes(target.read_bytes().replace(b"\r\n", b"\n"))
    apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2 body"))

    assert b"\r" not in target.read_bytes()
    assert b"\r" not in state_path(tmp_path).read_bytes()


def test_dangling_symlink_target_is_refused(tmp_path: Path) -> None:
    """``Path.exists()`` follows the link and returns ``False`` for a broken one.

    Without the symlink check, the diff would report CREATE. The symlink-aware
    ``apply_plan`` would then raise.
    """
    link = tmp_path / "AGENTS.md"
    link.symlink_to(tmp_path / "does-not-exist")
    proj = block("AGENTS.md", "1", "framework block")

    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError) as excinfo:
            call(tmp_path, proj)
        assert "symlink" in str(excinfo.value)

    assert link.is_symlink() and not link.exists()
    assert not state_path(tmp_path).exists()


def test_symlink_to_a_real_target_is_refused(tmp_path: Path) -> None:
    """``os.replace`` renames over the link itself.

    The real file behind the link would keep the old content. The link path would
    become a regular file with no error.
    """
    real = tmp_path / "real.md"
    apply_managed_file(tmp_path, block("real.md", "1", "v1 body"))
    original = real.read_bytes()
    link = tmp_path / "AGENTS.md"
    link.symlink_to(real)

    with pytest.raises(ManagedFileError) as excinfo:
        apply_managed_file(tmp_path, block("AGENTS.md", "2", "v2 body"))

    assert "symlink" in str(excinfo.value)
    assert link.is_symlink()
    assert real.read_bytes() == original


def test_symlinked_state_directory_is_refused(tmp_path: Path) -> None:
    """A ``.protean`` symlink would let the state read and write reach outside the root."""
    outside = tmp_path.parent / "outside_dot_protean"
    outside.mkdir()
    (tmp_path / ".protean").symlink_to(outside, target_is_directory=True)
    proj = block("AGENTS.md", "1", "framework block")

    with pytest.raises(ManagedFileError, match="symlink"):
        load_state(tmp_path)
    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError, match="symlink"):
            call(tmp_path, proj)

    assert not (outside / "dx-state.json").exists()
    assert not (tmp_path / "AGENTS.md").exists()


def test_symlinked_state_file_is_refused(tmp_path: Path) -> None:
    """A ``dx-state.json`` symlink would let a write follow the link out of the project."""
    (tmp_path / ".protean").mkdir()
    outside = tmp_path.parent / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    state_path(tmp_path).symlink_to(outside)

    with pytest.raises(ManagedFileError, match="symlink"):
        apply_managed_file(tmp_path, block("AGENTS.md", "1", "framework block"))

    assert outside.read_text(encoding="utf-8") == "{}"


def test_absolute_target_is_refused(tmp_path: Path) -> None:
    """An absolute target would discard the root and write anywhere on disk.

    ``root / "/abs/path"`` is ``/abs/path``, so the containment check cannot catch
    it. Only the absolute-path check does.
    """
    outside = tmp_path.parent / "outside.md"
    outside.write_text("user content\n", encoding="utf-8")
    proj = block(str(outside), "1", "framework block")

    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError) as excinfo:
            call(tmp_path / "project", proj)
        assert "absolute" in str(excinfo.value)

    assert outside.read_text(encoding="utf-8") == "user content\n"


def test_target_climbing_out_with_dotdot_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text('{"kept": 1}\n', encoding="utf-8")
    proj = json_keys("../outside.json", "1", {"servers": {}})

    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError) as excinfo:
            call(root, proj)
        assert "outside the project root" in str(excinfo.value)

    assert outside.read_text(encoding="utf-8") == '{"kept": 1}\n'
    assert not state_path(root).exists()


def test_target_under_a_symlinked_directory_is_refused(tmp_path: Path) -> None:
    """The symlink check reads only the final path component.

    The writer resolves the whole path before the containment test, and that step
    catches a symlinked parent directory.
    """
    root = tmp_path / "project"
    root.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "AGENTS.md").write_text("user content\n", encoding="utf-8")
    (root / "link").symlink_to(elsewhere, target_is_directory=True)
    proj = block("link/AGENTS.md", "1", "framework block")

    for call in (diff_managed_file, apply_managed_file):
        with pytest.raises(ManagedFileError) as excinfo:
            call(root, proj)
        assert "outside the project root" in str(excinfo.value)

    assert (elsewhere / "AGENTS.md").read_text(encoding="utf-8") == "user content\n"


def test_empty_target_is_refused(tmp_path: Path) -> None:
    """An empty target names the project root itself, which is a directory."""
    with pytest.raises(ManagedFileError) as excinfo:
        diff_managed_file(tmp_path, block("", "1", "framework block"))

    assert "non-empty" in str(excinfo.value)

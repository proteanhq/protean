from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from protean.scaffold import (
    ApplyError,
    ChangePlan,
    ConfigOperation,
    CreateFileOperation,
    EditFileOperation,
    apply_plan,
)
from protean.scaffold.apply import (
    _entry_folds_case,
    _fs_folds_case,
    _probe_folds_case,
    _same_entry,
)

# The tests touch only the filesystem, and the autouse fixture would build a
# ``Domain`` that no test uses.
pytestmark = pytest.mark.no_test_domain


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _tmp_folds_case(directory: Path) -> bool:
    # The platform is an unreliable guide on macOS, so the tests probe the
    # filesystem under ``tmp_path`` directly.
    probe = directory / "CaseProbe"
    probe.mkdir()
    folds_case = (directory / "caseprobe").exists()
    probe.rmdir()
    return folds_case


def test_apply_writes_every_create_operation(tmp_path):
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/order/__init__.py", content="pkg init\n"),
            CreateFileOperation(
                path="src/pkg/order/aggregate.py", content="class Order:\n    pass\n"
            ),
            CreateFileOperation(path="top.txt", content="at the root\n"),
        ),
    )

    written = apply_plan(str(tmp_path), plan)

    assert written == (
        "src/pkg/order/__init__.py",
        "src/pkg/order/aggregate.py",
        "top.txt",
    )
    assert (tmp_path / "src/pkg/order/__init__.py").read_text() == "pkg init\n"
    assert (
        tmp_path / "src/pkg/order/aggregate.py"
    ).read_text() == "class Order:\n    pass\n"
    assert (tmp_path / "top.txt").read_text() == "at the root\n"
    assert (tmp_path / "src/pkg/order").is_dir()


def test_empty_plan_writes_nothing_and_returns_empty(tmp_path):
    before = _snapshot(tmp_path)

    written = apply_plan(str(tmp_path), ChangePlan())

    assert written == ()
    assert _snapshot(tmp_path) == before


def test_conflict_preflight_refuses_and_writes_nothing(tmp_path):
    existing = tmp_path / "src/pkg/events.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("hand written\n")

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/aggregate.py", content="new file\n"),
            CreateFileOperation(path="src/pkg/events.py", content="would clobber\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "events.py" in str(excinfo.value)
    assert existing.read_text() == "hand written\n"
    assert not (tmp_path / "src/pkg/aggregate.py").exists()
    assert _snapshot(tmp_path) == before


def test_conflict_preflight_refuses_a_broken_symlink_target(tmp_path):
    # ``Path.exists()`` follows the link and returns ``False`` for a broken one, so a
    # conflict check that ignores symlinks would write through the link.
    link = tmp_path / "src/pkg/aggregate.py"
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / "does-not-exist")
    assert link.is_symlink() and not link.exists()

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/aggregate.py", content="new file\n"),
        ),
    )

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "aggregate.py" in str(excinfo.value)
    assert link.is_symlink() and not link.exists()


def test_edit_operation_is_rejected_and_writes_nothing(tmp_path):
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/aggregate.py", content="new file\n"),
            EditFileOperation(path="src/pkg/existing.py", diff="@@ -1 +1 @@\n-a\n+b\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "create operations only" in str(excinfo.value)
    assert not (tmp_path / "src/pkg/aggregate.py").exists()
    assert _snapshot(tmp_path) == before


def test_config_operation_is_rejected_and_writes_nothing(tmp_path):
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/aggregate.py", content="new file\n"),
            ConfigOperation(key_path=("databases", "default"), value={"provider": "x"}),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "create operations only" in str(excinfo.value)
    assert not (tmp_path / "src/pkg/aggregate.py").exists()
    assert _snapshot(tmp_path) == before


def test_mid_apply_failure_rolls_the_tree_back(tmp_path):
    (tmp_path / "keep.txt").write_text("pre-existing\n")

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="pkg/thing.py", content="op one\n"),
            # ``pkg/thing.py`` is a file, so the write under it fails.
            CreateFileOperation(path="pkg/thing.py/nested.py", content="op two\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "rolled back" in str(excinfo.value)
    assert not (tmp_path / "pkg/thing.py").exists()
    assert not (tmp_path / "pkg").exists()
    assert (tmp_path / "keep.txt").read_text() == "pre-existing\n"
    assert _snapshot(tmp_path) == before


def test_rollback_leaves_a_preexisting_directory_intact(tmp_path):
    package_dir = tmp_path / "src" / "pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text("existing module\n")

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/thing.py", content="op one\n"),
            CreateFileOperation(path="src/pkg/thing.py/nested.py", content="op two\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError):
        apply_plan(str(tmp_path), plan)

    # This call did not create ``src/pkg/``, so the rollback leaves it in place.
    assert not (package_dir / "thing.py").exists()
    assert package_dir.is_dir()
    assert (package_dir / "domain.py").read_text() == "existing module\n"
    assert _snapshot(tmp_path) == before


def test_rollback_undoes_many_files_and_deep_dirs_on_a_non_last_failure(tmp_path):
    (tmp_path / "keep.txt").write_text("pre-existing\n")

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/order/__init__.py", content="one\n"),
            CreateFileOperation(path="src/pkg/order/aggregate.py", content="two\n"),
            # ``aggregate.py`` is a file, so the write under it fails before the last
            # op runs.
            CreateFileOperation(
                path="src/pkg/order/aggregate.py/nested.py", content="three\n"
            ),
            CreateFileOperation(path="src/pkg/other.py", content="never reached\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError):
        apply_plan(str(tmp_path), plan)

    assert not (tmp_path / "src/pkg/order/__init__.py").exists()
    assert not (tmp_path / "src/pkg/order/aggregate.py").exists()
    assert not (tmp_path / "src").exists()
    assert not (tmp_path / "src/pkg/other.py").exists()
    assert (tmp_path / "keep.txt").read_text() == "pre-existing\n"
    assert _snapshot(tmp_path) == before


def test_rollback_unlinks_a_partial_file_from_a_failed_write(tmp_path):
    # Rollback has to unlink the partial file, so the "the project is unchanged" text
    # in ``ApplyError`` stays true. The test guards a regression in which the applier
    # tracked a target only after its write succeeded.
    (tmp_path / "keep.txt").write_text("pre-existing\n")

    plan = ChangePlan(
        operations=(
            # A lone surrogate cannot encode to UTF-8. ``write_text`` creates the file
            # and then raises while it encodes, so an empty file stays behind.
            CreateFileOperation(path="src/pkg/broken.py", content="a\ud800b"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "rolled back" in str(excinfo.value)
    assert not (tmp_path / "src/pkg/broken.py").exists()
    assert not (tmp_path / "src").exists()
    assert _snapshot(tmp_path) == before


def test_absolute_path_is_refused_and_writes_nothing(tmp_path):
    # ``root / '/abs'`` is ``'/abs'``, so an absolute path escapes the project root.
    outside = tmp_path.parent / "escaped.py"
    plan = ChangePlan(
        operations=(CreateFileOperation(path=str(outside), content="nope\n"),),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "absolute path" in str(excinfo.value)
    assert not outside.exists()
    assert _snapshot(tmp_path) == before


def test_absolute_path_inside_the_root_is_still_refused(tmp_path):
    # A containment check alone would accept this path, because
    # ``root / '/root/src/a.py'`` resolves back under the root.
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path=str(tmp_path / "src/a.py"), content="nope\n"),
        ),
    )

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "absolute path" in str(excinfo.value)
    assert "must be relative" in str(excinfo.value)
    assert _snapshot(tmp_path) == {}


def test_parent_escaping_path_is_refused_and_writes_nothing(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = ChangePlan(
        operations=(CreateFileOperation(path="../escaped.py", content="nope\n"),),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(root), plan)

    assert "outside the project root" in str(excinfo.value)
    assert not (tmp_path / "escaped.py").exists()
    assert _snapshot(tmp_path) == before


def test_a_rollback_that_cannot_remove_a_file_says_so(tmp_path):
    # The patched unlink fails the way a read-only parent directory makes it fail. The
    # directory then stays non-empty, so its rmdir fails too.
    real_unlink = Path.unlink

    def refuse_unlink(self, *args, **kwargs):
        if self.name == "one.py":
            raise PermissionError(13, "Permission denied", str(self))
        return real_unlink(self, *args, **kwargs)

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="pkg/one.py", content="op one\n"),
            # ``pkg/one.py`` is a file, so the write under it fails and starts the
            # rollback.
            CreateFileOperation(path="pkg/one.py/nested.py", content="op two\n"),
        ),
    )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Path, "unlink", refuse_unlink)
        with pytest.raises(ApplyError) as excinfo:
            apply_plan(str(tmp_path), plan)

    message = str(excinfo.value)
    assert "could not remove everything" in message
    assert "the project is unchanged" not in message
    assert f"{tmp_path / 'pkg/one.py'}, {tmp_path / 'pkg'}" in message
    assert (tmp_path / "pkg/one.py").read_text() == "op one\n"
    assert (tmp_path / "pkg").is_dir()


def test_non_string_path_is_refused(tmp_path):
    plan = ChangePlan(
        operations=(CreateFileOperation(path=None, content="x\n"),),  # type: ignore[arg-type]
    )

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "string path" in str(excinfo.value)
    assert _snapshot(tmp_path) == {}


def test_non_string_content_is_refused(tmp_path):
    plan = ChangePlan(
        operations=(CreateFileOperation(path="src/pkg/thing.py", content=None),),  # type: ignore[arg-type]
    )

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "string content" in str(excinfo.value)
    assert _snapshot(tmp_path) == {}


def test_duplicate_paths_in_one_plan_are_refused(tmp_path):
    # Both ops would pass the conflict check. The second would then truncate the first.
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/thing.py", content="first\n"),
            CreateFileOperation(path="src/pkg/thing.py", content="second\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "twice" in str(excinfo.value)
    assert not (tmp_path / "src/pkg/thing.py").exists()
    assert _snapshot(tmp_path) == before


def test_differently_spelled_duplicate_paths_are_refused(tmp_path):
    # ``a.py``, ``./a.py`` and ``dir/../a.py`` name one file, which a compare of raw
    # path strings misses.
    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/thing.py", content="first\n"),
            CreateFileOperation(path="./src/pkg/thing.py", content="second\n"),
            CreateFileOperation(path="src/pkg/sub/../thing.py", content="third\n"),
        ),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(tmp_path), plan)

    assert "twice" in str(excinfo.value)
    assert not (tmp_path / "src/pkg/thing.py").exists()
    assert _snapshot(tmp_path) == before


def test_case_variant_duplicates_follow_the_filesystem(tmp_path):
    # ``Thing.py`` and ``thing.py`` are one file only on a filesystem that folds case.
    folds_case = _tmp_folds_case(tmp_path)

    plan = ChangePlan(
        operations=(
            CreateFileOperation(path="src/pkg/Thing.py", content="upper\n"),
            CreateFileOperation(path="src/pkg/thing.py", content="lower\n"),
        ),
    )

    if folds_case:
        before = _snapshot(tmp_path)
        with pytest.raises(ApplyError) as excinfo:
            apply_plan(str(tmp_path), plan)
        assert "twice" in str(excinfo.value)
        assert _snapshot(tmp_path) == before
    else:
        written = apply_plan(str(tmp_path), plan)
        assert written == ("src/pkg/Thing.py", "src/pkg/thing.py")
        assert (tmp_path / "src/pkg/Thing.py").read_text() == "upper\n"
        assert (tmp_path / "src/pkg/thing.py").read_text() == "lower\n"


def test_a_root_that_cannot_be_compared_reads_as_case_sensitive(tmp_path):
    # The probe can read neither spelling of a missing root.
    assert _fs_folds_case(tmp_path / "missing") is False


@pytest.mark.skipif(sys.platform != "linux", reason="/ folds case on macOS")
def test_the_filesystem_root_reads_as_case_sensitive_on_linux():
    # ``/`` has no cased letter, so the root flip alone cannot tell.
    assert _fs_folds_case(Path("/")) is False


def test_the_probe_file_reports_the_filesystem_and_is_removed(tmp_path):
    folds_case = _tmp_folds_case(tmp_path)

    assert _probe_folds_case(tmp_path) is folds_case
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not block writes")
@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores chmod"
)
def test_a_probe_file_that_cannot_be_created_keeps_the_guard_on(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert _probe_folds_case(locked) is True
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o700)


def test_a_root_without_a_cased_letter_falls_back_to_the_probe(tmp_path, monkeypatch):
    folds_case = _tmp_folds_case(tmp_path)
    monkeypatch.chdir(tmp_path)
    os.utime(tmp_path, ns=(0, 0))

    # ``.`` has no cased letter, and the empty directory has no entry to flip.
    assert _fs_folds_case(Path(".")) is folds_case
    assert tmp_path.stat().st_mtime_ns != 0
    assert list(tmp_path.iterdir()) == []


def test_a_root_without_a_cased_letter_reads_an_entry_without_writing(
    tmp_path, monkeypatch
):
    folds_case = _tmp_folds_case(tmp_path)
    (tmp_path / "Thing.py").write_text("x\n")
    monkeypatch.chdir(tmp_path)
    os.utime(tmp_path, ns=(0, 0))

    assert _fs_folds_case(Path(".")) is folds_case
    assert tmp_path.stat().st_mtime_ns == 0


def test_a_root_with_a_cased_letter_writes_no_probe_file(tmp_path):
    folds_case = _tmp_folds_case(tmp_path)
    os.utime(tmp_path, ns=(0, 0))

    assert _fs_folds_case(tmp_path) is folds_case
    assert tmp_path.stat().st_mtime_ns == 0


def test_an_entry_with_a_cased_name_reports_the_filesystem(tmp_path):
    folds_case = _tmp_folds_case(tmp_path)
    (tmp_path / "1").mkdir()
    (tmp_path / "Thing.py").write_text("x\n")
    before = sorted(p.name for p in tmp_path.iterdir())

    assert _entry_folds_case(tmp_path) is folds_case
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_a_broken_symlink_entry_reports_the_filesystem(tmp_path):
    folds_case = _tmp_folds_case(tmp_path)
    try:
        (tmp_path / "Link").symlink_to(tmp_path / "missing")
    except OSError:
        pytest.skip("symlinks are unavailable")

    # ``samefile`` would follow the link and read as case-sensitive.
    assert _entry_folds_case(tmp_path) is folds_case
    assert [p.name for p in tmp_path.iterdir()] == ["Link"]


def test_entries_without_a_cased_letter_give_no_answer(tmp_path):
    (tmp_path / "1").mkdir()
    (tmp_path / "2").write_text("x\n")

    assert _entry_folds_case(tmp_path) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["1", "2"]


def test_entries_outside_ascii_give_no_answer(tmp_path):
    # A filesystem can fold a non-ASCII name differently from ``str.swapcase``.
    (tmp_path / "Ä").write_text("x\n")

    assert _entry_folds_case(tmp_path) is None


def test_another_callers_probe_file_gives_no_answer(tmp_path):
    # Another caller can remove its probe file between the listing and the check.
    (tmp_path / ".CaseProbe-abc").write_text("")

    assert _entry_folds_case(tmp_path) is None


def test_a_directory_that_cannot_be_listed_gives_no_answer(tmp_path):
    assert _entry_folds_case(tmp_path / "Missing") is None


def test_an_entry_that_is_gone_gives_no_answer(tmp_path):
    assert _same_entry(tmp_path, "Gone") is None


def _lstat_failing_on(monkeypatch, failing_name: str, exc: OSError) -> None:
    real_lstat = os.lstat

    def lstat(path, *args, **kwargs):
        if os.path.basename(path) == failing_name:
            raise exc
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr("protean.scaffold.apply.os.lstat", lstat)


def test_an_error_reading_the_flipped_name_gives_no_answer(tmp_path, monkeypatch):
    (tmp_path / "Foo").write_text("x\n")
    _lstat_failing_on(monkeypatch, "fOO", PermissionError("denied"))

    assert _same_entry(tmp_path, "Foo") is None


def test_an_entry_removed_between_lookups_gives_no_answer(tmp_path, monkeypatch):
    (tmp_path / "Foo").write_text("x\n")
    real_lstat = os.lstat

    def lstat(path, *args, **kwargs):
        if os.path.basename(path) == "fOO":
            (tmp_path / "Foo").unlink()
            raise FileNotFoundError(path)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr("protean.scaffold.apply.os.lstat", lstat)

    assert _same_entry(tmp_path, "Foo") is None


def test_an_entry_replaced_between_lookups_gives_no_answer(tmp_path, monkeypatch):
    (tmp_path / "Foo").write_text("x\n")
    (tmp_path / "1").write_text("y\n")
    real_lstat = os.lstat

    def lstat(path, *args, **kwargs):
        if os.path.basename(path) == "fOO":
            os.replace(tmp_path / "1", tmp_path / "Foo")
            raise FileNotFoundError(path)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr("protean.scaffold.apply.os.lstat", lstat)

    assert _same_entry(tmp_path, "Foo") is None


def test_a_missing_flipped_name_reads_as_case_sensitive(tmp_path, monkeypatch):
    (tmp_path / "Foo").write_text("x\n")
    _lstat_failing_on(monkeypatch, "fOO", FileNotFoundError("fOO"))

    assert _same_entry(tmp_path, "Foo") is False


def test_two_files_that_differ_only_in_case_read_as_case_sensitive(tmp_path):
    if _tmp_folds_case(tmp_path):
        pytest.skip("tmp_path folds case")
    (tmp_path / "Foo").write_text("upper\n")
    (tmp_path / "fOO").write_text("lower\n")

    assert _entry_folds_case(tmp_path) is False


def test_hard_linked_case_spellings_read_as_case_sensitive(tmp_path):
    if _tmp_folds_case(tmp_path):
        pytest.skip("tmp_path folds case")
    (tmp_path / "Foo").write_text("x\n")
    try:
        os.link(tmp_path / "Foo", tmp_path / "fOO")
    except OSError:
        pytest.skip("hard links are unavailable")

    # The two spellings share an inode, and the listing shows both.
    assert _entry_folds_case(tmp_path) is False


def test_a_probe_file_that_cannot_be_removed_is_reported(tmp_path, monkeypatch):
    real_unlink = os.unlink

    def refuse_unlink(path, *args, **kwargs):
        if os.path.basename(path).startswith(".CaseProbe-"):
            raise PermissionError(13, "Permission denied", str(path))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", refuse_unlink)
    with pytest.raises(ApplyError) as excinfo:
        _probe_folds_case(tmp_path)

    (probe,) = tmp_path.iterdir()
    assert str(probe) in str(excinfo.value)


def test_a_probe_file_already_removed_is_ignored(tmp_path, monkeypatch):
    real_unlink = os.unlink

    def unlink_twice(path, *args, **kwargs):
        real_unlink(path, *args, **kwargs)
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_twice)
    assert _probe_folds_case(tmp_path) is _tmp_folds_case(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_missing_project_directory_is_refused_and_creates_nothing(tmp_path):
    # The applier never creates a project, so parent creation must not build a whole
    # tree under a mistyped path.
    missing = tmp_path / "typo-project"
    plan = ChangePlan(
        operations=(CreateFileOperation(path="src/pkg/thing.py", content="x\n"),),
    )

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(missing), plan)

    assert "existing project directory" in str(excinfo.value)
    assert not missing.exists()
    assert _snapshot(tmp_path) == {}


def test_project_path_that_is_a_file_is_refused(tmp_path):
    not_a_dir = tmp_path / "domain.py"
    not_a_dir.write_text("handwritten\n")
    plan = ChangePlan(
        operations=(CreateFileOperation(path="thing.py", content="x\n"),),
    )

    before = _snapshot(tmp_path)
    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(not_a_dir), plan)

    assert "not a directory" in str(excinfo.value)
    assert _snapshot(tmp_path) == before


def test_empty_plan_on_a_missing_project_is_refused(tmp_path):
    # The applier checks the project directory before it reads the plan.
    missing = tmp_path / "typo-project"

    with pytest.raises(ApplyError) as excinfo:
        apply_plan(str(missing), ChangePlan())

    assert "existing project directory" in str(excinfo.value)
    assert not missing.exists()

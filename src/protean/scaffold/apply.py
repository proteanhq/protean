"""Apply a change plan to a project in one atomic step."""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

from protean.scaffold.change_plan import ChangePlan, CreateFileOperation

__all__ = ["ApplyError", "apply_plan"]


def _exists(path: Path) -> bool:
    """Return whether anything is on disk at *path*, a broken symlink included.

    ``Path.exists()`` returns ``False`` for a symlink whose target is missing.
    The pre-flight would then write through the link, and the rollback would
    miss one left behind.
    """
    return path.exists() or path.is_symlink()


_PROBE_PREFIX = ".CaseProbe-"


def _fs_folds_case(root: Path) -> bool:
    """Return whether the filesystem that holds *root* folds path case.

    When *root* has a cased letter, the check compares *root* with its
    case-flipped spelling, and a root that cannot be read reads as ``False``.
    Otherwise it flips the name of an entry in *root*. When no entry gives an
    answer, it creates a temporary probe file in *root*, checks the flipped
    name and removes the probe file. A probe file that cannot be created reads
    as ``True``.
    """
    swapped = str(root).swapcase()
    if swapped != str(root):
        try:
            return os.path.samefile(root, swapped)
        except OSError:
            return False

    entry_folds = _entry_folds_case(root)
    if entry_folds is not None:
        return entry_folds
    return _probe_folds_case(root)


def _same_entry(directory: Path, name: str) -> bool | None:
    """Return whether *name* and its case-flipped spelling are one entry in *directory*.

    Returns ``None`` when either lookup fails for a reason other than a missing
    flipped name, or when *name* changes between the lookups.
    """
    # ``lstat`` reads a symlink itself. ``samefile`` follows the link and raises
    # on a broken one.
    try:
        entry = os.lstat(directory / name)
    except OSError:
        return None
    try:
        flipped = os.lstat(directory / name.swapcase())
    except FileNotFoundError:
        # Another process can remove *name* between the two lookups, and the
        # flipped lookup then fails on a case-folding filesystem too.
        try:
            again = os.lstat(directory / name)
        except OSError:
            return None
        return False if os.path.samestat(entry, again) else None
    except OSError:
        return None
    return os.path.samestat(entry, flipped)


def _entry_folds_case(directory: Path) -> bool | None:
    """Return whether *directory* folds case, judged by an entry with an ASCII letter.

    Only an entry whose name is ASCII and holds an ASCII letter counts, and
    probe files are skipped. Returns ``None`` when *directory* cannot be listed
    or no such entry can be read.
    """
    # Every case-insensitive filesystem folds ASCII letters. Outside ASCII, the
    # filesystem's folding can differ from ``str.swapcase``, so a flipped name
    # that does not exist proves nothing.
    try:
        with os.scandir(directory) as entries:
            names = [entry.name for entry in entries]
    except OSError:
        return None
    cased = [
        name
        for name in names
        if name.isascii()
        and name != name.swapcase()
        and not name.startswith(_PROBE_PREFIX)
    ]
    # A case-folding directory cannot list two spellings of one name. Hard links
    # can make two such spellings one inode on a case-sensitive filesystem.
    listed = set(names)
    if any(name.swapcase() in listed for name in cased):
        return False
    for name in cased:
        folds = _same_entry(directory, name)
        if folds is not None:
            return folds
    return None


def _probe_folds_case(directory: Path) -> bool:
    """Return whether *directory* folds case, judged by a temporary probe file.

    Creates a probe file with a cased name in *directory*, checks its flipped
    name and removes the probe file. Returns ``True`` when the probe file
    cannot be created or read, so the duplicate guard stays on.

    Raises:
        ApplyError: The probe file cannot be removed.
    """
    try:
        fd, probe = tempfile.mkstemp(prefix=_PROBE_PREFIX, dir=directory)
    except OSError:
        return True
    # Windows cannot unlink an open file.
    os.close(fd)
    try:
        return _same_entry(directory, os.path.basename(probe)) is not False
    finally:
        try:
            os.unlink(probe)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ApplyError(
                f"apply could not remove its case probe file {probe}: {exc}. "
                "Remove the file and run apply again."
            ) from exc


class ApplyError(Exception):
    """An apply failure that the user can fix.

    Examples are a missing project directory, an unsupported operation, a
    target that already exists, or an I/O error during a write. The CLI prints
    the message with a failure exit code. For an I/O error the rollback has
    already run, and the message says the project is unchanged or lists what is
    still on disk.
    """


def apply_plan(project_path: str, plan: ChangePlan) -> tuple[str, ...]:
    """Write the files of *plan* under *project_path*, all or nothing.

    The applier supports create operations only. It never overwrites a path.
    Every check runs before the first target write. The case check can itself
    write a temporary probe file in the root and remove it before the other
    checks. It does so for a plan with two or more operations, when the
    resolved root has no cased letter and the check cannot list the root or
    finds no readable entry whose ASCII name has a letter. An entry whose name
    starts with the probe prefix does not count. When a write fails partway, the applier deletes
    the files and directories it created. The error names any path the applier
    cannot remove. The applier never removes a directory that existed before.
    It creates any missing directory on the way to a target, such as the
    ``src/<package>/`` a create needs.

    Args:
        project_path: The project root, an existing directory that the applier
            never creates. Each operation's ``path`` is relative to it.
        plan: A plan of create operations only.

    Returns:
        The relative paths written, in plan order. An empty plan returns an
        empty tuple.

    Raises:
        ApplyError: *project_path* is not an existing directory, the plan holds
            an operation other than a create, or a target already exists.
            It also raises for a path or content that is not a string. It
            raises for an absolute path and for a path outside the project
            root. It raises when two operations write one path, and when the
            case check cannot remove its probe file. When a write fails
            partway, it raises after the rollback.
    """
    root = Path(project_path)
    # The parent walk creates missing directories, so without this check a
    # mistyped path would get a whole new tree.
    if not root.is_dir():
        raise ApplyError(
            f"apply needs an existing project directory, but {project_path!r} is "
            "not a directory."
        )
    root_resolved = root.resolve()

    # The filesystem that holds the project decides whether ``Thing.py`` and
    # ``thing.py`` are one file. On a
    # case-insensitive filesystem, a duplicate check on the raw string would let
    # the second create truncate the first.
    # One operation cannot repeat a target, so a single-create plan skips the
    # check and its probe file.
    fold_case = len(plan.operations) > 1 and _fs_folds_case(root_resolved)

    creates = _validated_creates(plan, root, root_resolved, fold_case)

    # Every target is checked before the first write, so a later conflict never
    # leaves an earlier file on disk.
    for op in creates:
        if _exists(root / op.path):
            raise ApplyError(
                f"apply would overwrite an existing path: {op.path!r}. Refusing "
                "to clobber it; apply is create-only and all-or-nothing. Remove "
                "the file or apply into a clean project."
            )

    _write_creates(root, creates)

    return tuple(op.path for op in creates)


def _validated_creates(
    plan: ChangePlan, root: Path, root_resolved: Path, fold_case: bool
) -> list[CreateFileOperation]:
    """Return the plan's create operations after checking each one.

    Raises:
        ApplyError: An operation is not a create, is badly typed, has an
            absolute path, points outside the project root, or repeats an
            earlier target.
    """
    creates: list[CreateFileOperation] = []
    seen_targets: set[str] = set()
    for op in plan.operations:
        if not isinstance(op, CreateFileOperation):
            raise ApplyError(
                f"apply supports create operations only, but the plan contains a "
                f"{op.kind!r} operation. Editing files and patching config are "
                "not applied yet."
            )
        target = _checked_target(op, root, root_resolved)
        # Two creates of one path both pass the pre-flight, and the second would
        # truncate the first. The key is the resolved target, so ``a.py``,
        # ``./a.py`` and ``dir/../a.py`` match.
        resolved = str(target)
        key = resolved.casefold() if fold_case else resolved
        if key in seen_targets:
            raise ApplyError(f"apply refuses a plan that writes {op.path!r} twice.")
        seen_targets.add(key)
        creates.append(op)
    return creates


def _checked_target(op: CreateFileOperation, root: Path, root_resolved: Path) -> Path:
    """Return the resolved target of a create operation that passes every check.

    Raises:
        ApplyError: *op* carries a non-string path or content, has an absolute
            path, or resolves outside the project root.
    """
    # A hand-built or JSON-loaded op can carry a non-string path or content,
    # which would raise a raw ``TypeError`` during the write, outside the
    # rollback.
    if not isinstance(op.path, str):
        raise ApplyError(f"apply needs a string path, got {type(op.path).__name__}.")
    if not isinstance(op.content, str):
        raise ApplyError(
            f"apply needs string content for {op.path!r}, got "
            f"{type(op.content).__name__}."
        )
    # ``root / "/abs"`` discards the root, so the containment check below misses
    # an absolute path that points inside the project. ``drive`` catches the
    # Windows drive-relative form (``C:file.py``), which is neither absolute nor
    # relative to the root.
    candidate = Path(op.path)
    if candidate.is_absolute() or candidate.drive:
        raise ApplyError(
            f"apply refuses an absolute path: {op.path!r}. Operation paths "
            "must be relative to the project root."
        )
    # A path with ``..`` segments can resolve outside the project.
    target = (root / op.path).resolve()
    if not target.is_relative_to(root_resolved):
        raise ApplyError(
            f"apply refuses a path outside the project root: {op.path!r}. "
            "Operation paths must stay under the project."
        )
    return target


def _write_creates(root: Path, creates: list[CreateFileOperation]) -> None:
    """Write each create under *root*, and roll back the written ones if a write fails.

    Raises:
        ApplyError: A write fails. The message names the cause and any path the
            rollback could not remove.
    """
    written: list[Path] = []
    created_dirs: list[Path] = []
    try:
        for op in creates:
            target = root / op.path
            _ensure_parents(target.parent, created_dirs)
            # ``write_text`` creates the file before it encodes and writes the
            # content, so a failed write can leave an empty file. Recording the
            # target first lets the rollback delete it.
            written.append(target)
            target.write_text(op.content, encoding="utf-8")
    except Exception as exc:
        leftover = _rollback(written, created_dirs)
        if leftover:
            paths = ", ".join(str(path) for path in leftover)
            raise ApplyError(
                f"apply failed, and rollback could not remove everything it had "
                f"written. Still on disk: {paths}. Remove them before retrying. "
                f"Cause: {exc}"
            ) from exc
        raise ApplyError(
            f"apply failed and was rolled back; the project is unchanged. Cause: {exc}"
        ) from exc


def _ensure_parents(directory: Path, created_dirs: list[Path]) -> None:
    """Create *directory* and its missing ancestors, and record each in *created_dirs*.

    It records only the directories it creates. The rollback then never removes
    an ancestor that existed before. A ``mkdir`` under an existing file raises
    ``NotADirectoryError``, and the caller then rolls back.
    """
    missing: list[Path] = []
    current = directory
    # The filesystem root is its own parent, so the walk stops there even if
    # the root reads as missing.
    while not _exists(current) and current.parent != current:
        missing.append(current)
        current = current.parent

    # ``missing`` is deepest-first, and each parent must exist before its child.
    for dir_path in reversed(missing):
        dir_path.mkdir()
        created_dirs.append(dir_path)


def _rollback(written: list[Path], created_dirs: list[Path]) -> tuple[Path, ...]:
    """Delete the files written, then the directories created, and return what is left.

    Directories go deepest-first and only when empty, so a directory that holds
    other content stays. A failed removal never masks the caller's error. The
    path comes back in the return value instead. A recorded path that was never
    created does not count as left.
    """
    leftover: list[Path] = []

    for file_path in reversed(written):
        with contextlib.suppress(OSError):
            file_path.unlink()
        if _exists(file_path):
            leftover.append(file_path)

    # ``created_dirs`` is shallowest-first, and a child directory must go before
    # its parent.
    for dir_path in reversed(created_dirs):
        with contextlib.suppress(OSError):
            dir_path.rmdir()
        if _exists(dir_path):
            leftover.append(dir_path)

    return tuple(leftover)

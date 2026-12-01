"""The managed-file writer that ``protean dx`` uses to install and update files.

The writer puts a rendered file into a user's project. A later run writes the
file again and keeps the user's own edits.
:func:`~protean.scaffold.apply.apply_plan` only creates files. The writer calls
it to create a file. For a re-apply, the writer adds merge, diff and conflict
detection. An architecture decision record (ADR-0037) explains the state file and
the merge modes.

The state file ``.protean/dx-state.json`` holds one :class:`FileStateEntry` per
target path. The writer serializes it in the IR style of
:mod:`protean.scaffold.change_plan`. The entries are frozen dataclasses with
explicit ``to_dict`` and ``from_dict`` methods. The JSON dump has sorted keys and
a trailing newline. ``from_dict`` rejects a ``state_version`` marker it does not
know.

The writer reads a target in text mode, so every line ending arrives as LF. Every
hash covers that LF text, encoded as utf-8. A CRLF checkout of the same content
hashes the same as an LF one, so a platform newline difference never reads as a
conflict. A write keeps the line ending the file already uses.

Usage::

    from pathlib import Path
    from protean.dx import ManagedBlock, apply_managed_file

    managed = ManagedBlock(
        target="AGENTS.md",
        version="0.1.0",
        block_id="protean",
        body="Framework-owned guidance.",
        comment_prefix="<!-- ",
        comment_suffix=" -->",
    )
    result = apply_managed_file(Path("my_project"), managed)
    assert result.status.value in {"create", "update", "no_change"}
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from protean.scaffold.apply import ApplyError, apply_plan
from protean.scaffold.change_plan import (
    OWNERSHIP_GENERATED,
    ChangePlan,
    CreateFileOperation,
)

__all__ = [
    "STATE_VERSION",
    "ApplyResult",
    "ApplyStatus",
    "FileStateEntry",
    "ManagedBlock",
    "ManagedFile",
    "ManagedFileConflict",
    "ManagedFileError",
    "ManagedFileState",
    "ManagedJsonKeys",
    "ManagedWholeFile",
    "MergeMode",
    "apply_managed_file",
    "diff_managed_file",
    "load_state",
]

# Bump it on an incompatible change to the serialized shape.
# ManagedFileState.from_dict raises ValueError for any other value.
STATE_VERSION = "1.0"

_STATE_DIR = ".protean"
_STATE_FILENAME = "dx-state.json"

_MARKER_BEGIN = "PROTEAN:BEGIN"
_MARKER_END = "PROTEAN:END"

_NEWLINE_SNIFF_BYTES = 8192


class ManagedFileError(Exception):
    """Raised when a managed file cannot be diffed or applied.

    The causes include a managed-block target with a missing, duplicated or
    reversed marker, a target that is not the JSON object a JSON-keys merge needs,
    and a corrupt state file.
    """


class ManagedFileConflict(ManagedFileError):
    """Raised when the user edited the managed content, so a re-apply is refused.

    A ``check`` or ``diff`` verb reads both arguments to report what conflicts.

    Args:
        target: Path of the file, relative to the project root.
        managed: The block id for a managed-block target, or the managed key
            names for a JSON-keys target.
    """

    def __init__(self, target: str, managed: str) -> None:
        self.target = target
        self.managed = managed
        super().__init__(
            f"Managed-file conflict at {target!r}: the managed content {managed!r} "
            "was edited by hand and now differs from the incoming content. Refusing "
            "to overwrite it; resolve the edit and re-run."
        )


class MergeMode(StrEnum):
    """The merge mode a managed file applies."""

    BLOCK = "block"
    """Replace the body between two sentinel-comment markers in a text file."""

    JSON_KEYS = "json_keys"
    """Set the managed top-level keys of a JSON object and preserve the rest."""

    WHOLE_FILE = "whole_file"
    """Own the entire text file: the render is the whole content, with no
    user-owned region. A hand edit anywhere in the file is a conflict."""


class ApplyStatus(StrEnum):
    """Outcome of a diff or apply."""

    CREATE = "create"
    """The target is absent, and an apply creates it."""

    NO_CHANGE = "no_change"
    """On-disk slice matches the new slice and the version stamp matches."""

    UPDATE = "update"
    """The block is untouched or already equals the new content, so a write is safe."""

    CONFLICT = "conflict"
    """The on-disk slice was edited to something neither the state file nor the
    render expects. The writer writes nothing."""


@dataclass(frozen=True)
class ManagedBlock:
    """A request to manage one marked block in a text file.

    The block sits between a begin-marker line,
    ``<prefix>PROTEAN:BEGIN <block_id><suffix>``, and the matching end-marker
    line. An apply replaces only the body between the markers and keeps every byte
    outside them. The caller passes the comment syntax, so the writer can manage a
    block in any text format. For an HTML-comment file such as AGENTS.md, the
    caller passes ``"<!-- "`` and ``" -->"``. For a ``#``-comment config, it passes
    ``"# "`` and ``""``.

    The file holds one marker pair for this block id. Blocks of other tools, with
    other ids, may sit in the same file and stay untouched. A missing, duplicated
    or reversed marker for this id makes the apply raise
    :class:`ManagedFileError`, so the writer never overwrites the whole file.
    """

    target: str
    version: str
    block_id: str
    body: str
    comment_prefix: str
    comment_suffix: str = ""

    def __post_init__(self) -> None:
        if not self.block_id:
            raise ValueError("block_id must be a non-empty string")
        # A marker is one line, so a newline in any part of it breaks the parse.
        for name, value in (
            ("block_id", self.block_id),
            ("comment_prefix", self.comment_prefix),
            ("comment_suffix", self.comment_suffix),
        ):
            if "\n" in value:
                raise ValueError(f"{name} must not contain a newline")
        # A body line equal to a marker line would frame a second block. The parse
        # would then count two markers, and every later re-apply would raise.
        marker_lines = {self.begin_marker, self.end_marker}
        for line in self.body.split("\n"):
            if line in marker_lines:
                raise ValueError(
                    "body must not contain a line identical to a block marker "
                    f"({line!r}); it would frame a phantom block."
                )

    @property
    def mode(self) -> MergeMode:
        """The :class:`MergeMode` that names the kind of this request."""
        return MergeMode.BLOCK

    @property
    def begin_marker(self) -> str:
        """The full begin-marker line, comment syntax included."""
        return (
            f"{self.comment_prefix}{_MARKER_BEGIN} {self.block_id}{self.comment_suffix}"
        )

    @property
    def end_marker(self) -> str:
        """The full end-marker line, comment syntax included."""
        return (
            f"{self.comment_prefix}{_MARKER_END} {self.block_id}{self.comment_suffix}"
        )


@dataclass(frozen=True)
class ManagedJsonKeys:
    """A request to manage some keys of a JSON file.

    ``data`` holds the managed keys and their values. An apply replaces each
    managed key whole and keeps every other key on disk, nested values included.
    ``path`` names a nested object to merge into, such as ``("mcpServers",)``. With
    that path, the writer manages only ``mcpServers.protean`` in ``.mcp.json`` and
    keeps the user's other servers. An apply creates an absent path and keeps the
    other keys of the object at the path. An empty ``path`` merges at the top
    level.

    Raises:
        ValueError: ``data`` is empty, is not JSON-serializable, or has a key at
            any depth that is not a ``str``. A ``path`` segment is not a non-empty
            ``str``, or contains a newline.
    """

    target: str
    version: str
    data: Mapping[str, Any]
    path: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.data:
            raise ValueError("data must name at least one managed key")
        # A newline in a segment names no real key and garbles the error messages
        # that quote the path.
        for segment in self.path:
            if not isinstance(segment, str) or not segment:
                raise ValueError("each path segment must be a non-empty string")
            if "\n" in segment:
                raise ValueError("a path segment must not contain a newline")
        # The diff hashes and writes the managed values as JSON. This check raises
        # ValueError for a ``set``, ``bytes`` or a key that is not a string. Without
        # it, the diff path would raise a bare TypeError later.
        _reject_non_string_keys(dict(self.data), "data")
        try:
            _canonical_json(dict(self.data))
        except TypeError as exc:
            raise ValueError(
                f"data must be JSON-serializable with string keys: {exc}"
            ) from exc

    @property
    def mode(self) -> MergeMode:
        """The :class:`MergeMode` that names the kind of this request."""
        return MergeMode.JSON_KEYS

    @property
    def managed_keys(self) -> tuple[str, ...]:
        """The managed keys under ``path``, in the render's order."""
        return tuple(self.data.keys())


@dataclass(frozen=True)
class ManagedWholeFile:
    """A request to manage a whole text file.

    The rendered ``body`` is the whole file, and the user owns no region of it.
    The managed slice is the whole file too, so ``slice_hash`` equals
    ``file_hash``. After a hand edit anywhere, the file on disk differs from the
    render and from the recorded state. The diff reports that as a conflict.
    Cursor's ``.mdc`` rule file needs this mode. Its YAML frontmatter must start
    on the first line, so the file has no place for a marker line above it.

    ``render_agents_body`` leads ``body`` with a version-stamped H1. The Cursor
    renderer adds a stamp line too. The file on disk then names the pack version that
    rendered it. The writer also records the version in the state row, so a
    version bump gives ``UPDATE`` even for a byte-identical body.
    """

    target: str
    version: str
    body: str

    def __post_init__(self) -> None:
        # An empty body would create an empty file that manages nothing.
        if not self.body:
            raise ValueError("body must be a non-empty string")

    @property
    def mode(self) -> MergeMode:
        """The :class:`MergeMode` that names the kind of this request."""
        return MergeMode.WHOLE_FILE


ManagedFile = ManagedBlock | ManagedJsonKeys | ManagedWholeFile


@dataclass(frozen=True)
class FileStateEntry:
    """The version stamp and two hashes the state file records for one target.

    ``file_hash`` hashes the whole file the writer last wrote. ``slice_hash``
    hashes the managed slice it last wrote. The diff compares slices to decide the
    status. ``file_hash`` feeds only ``ApplyResult.outside_modified``.
    """

    version: str
    file_hash: str
    slice_hash: str

    def to_dict(self) -> dict[str, str]:
        """Return the entry as a JSON-ready dict."""
        return {
            "version": self.version,
            "file_hash": self.file_hash,
            "slice_hash": self.slice_hash,
        }

    @classmethod
    def from_dict(cls, data: Any, target: str) -> FileStateEntry:
        """Rebuild an entry from its serialized dict.

        Raises:
            ValueError: ``data`` is not an object, or a field is missing or is not
                a string.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"state entry for {target!r} must be an object, got {type(data).__name__}"
            )
        return cls(
            version=_require_str(data, "version", f"state entry {target!r}"),
            file_hash=_require_str(data, "file_hash", f"state entry {target!r}"),
            slice_hash=_require_str(data, "slice_hash", f"state entry {target!r}"),
        )


@dataclass(frozen=True)
class ManagedFileState:
    """The state file, which maps each target path to its :class:`FileStateEntry`."""

    entries: dict[str, FileStateEntry] = field(default_factory=dict)

    def with_entry(self, target: str, entry: FileStateEntry) -> ManagedFileState:
        """Return a new state with *target*'s entry set to *entry*."""
        new_entries = dict(self.entries)
        new_entries[target] = entry
        return ManagedFileState(entries=new_entries)

    def to_dict(self) -> dict[str, Any]:
        """Return the state as a JSON-ready dict with its ``state_version`` marker.

        Entries are sorted by target path, so the file on disk is stable.
        """
        return {
            "state_version": STATE_VERSION,
            "entries": {
                path: self.entries[path].to_dict() for path in sorted(self.entries)
            },
        }

    @classmethod
    def from_dict(cls, data: Any) -> ManagedFileState:
        """Rebuild a state from its serialized dict.

        Raises:
            ValueError: ``data`` or its ``entries`` map is not an object, the
                ``state_version`` is unknown, or an entry is malformed.
        """
        if not isinstance(data, dict):
            raise ValueError("A serialized ManagedFileState must be a mapping")
        version = data.get("state_version")
        if version != STATE_VERSION:
            raise ValueError(
                f"Unsupported state_version: {version!r}. "
                f"This build understands {STATE_VERSION!r}."
            )
        raw_entries = data.get("entries")
        if not isinstance(raw_entries, dict):
            raise ValueError("ManagedFileState 'entries' must be an object")
        entries = {
            str(target): FileStateEntry.from_dict(entry, str(target))
            for target, entry in raw_entries.items()
        }
        return cls(entries=entries)


@dataclass(frozen=True)
class ApplyResult:
    """The outcome of a diff or apply.

    Args:
        slice_hash: The hash of the newly rendered managed slice.
        content: The full file text the writer would write for ``CREATE`` or wrote
            for ``UPDATE``. ``None`` for ``NO_CHANGE`` and ``CONFLICT``.
        file_hash: The hash of ``content``, or ``None`` when ``content`` is.
        outside_modified: ``True`` when the file differs from the recorded file
            hash and the managed slice does not. The user then edited only outside
            the managed block. A ``check`` or ``diff`` verb
            can report it. It never triggers a write by itself.
    """

    target: str
    status: ApplyStatus
    version: str
    slice_hash: str
    content: str | None = None
    file_hash: str | None = None
    outside_modified: bool = False


def _require_str(data: dict[str, Any], key: str, context: str) -> str:
    if key not in data:
        raise ValueError(f"{context} is missing required field {key!r}")
    value = data[key]
    if not isinstance(value, str):
        raise ValueError(
            f"{context} field {key!r} must be a string, got {type(value).__name__}"
        )
    return value


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_json(obj: Any) -> str:
    """Serialize *obj* so that equal structures give the same string in any order."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _reject_non_string_keys(obj: Any, path: str) -> None:
    """Raise ``ValueError`` for any dict key in *obj* that is not a ``str``.

    ``json.dumps`` turns an ``int``, ``float``, ``bool`` or ``None`` key into a
    string without an error. The key on disk (``"1"``) would then never match the
    key the caller passed (``1``). The diff would then find the managed value
    missing and return ``CONFLICT`` on every re-apply.
    """
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise ValueError(
                    f"data must use string keys: {path} has key {key!r} "
                    f"of type {type(key).__name__}"
                )
            _reject_non_string_keys(value, f"{path}[{key!r}]")
    elif isinstance(obj, (list, tuple)):
        for index, item in enumerate(obj):
            _reject_non_string_keys(item, f"{path}[{index}]")


def _marker_line_positions(text: str, marker: str) -> list[int]:
    """Return the start offsets where *marker* fills a whole line of *text*.

    A marker keyword in the middle of a line does not count. A block id that is a
    prefix of a longer one does not count either.
    """
    positions: list[int] = []
    start = 0
    while True:
        idx = text.find(marker, start)
        if idx == -1:
            break
        at_line_start = idx == 0 or text[idx - 1] == "\n"
        line_end = idx + len(marker)
        at_line_end = line_end == len(text) or text[line_end] == "\n"
        if at_line_start and at_line_end:
            positions.append(idx)
        start = idx + 1
    return positions


def _find_unique_marker(text: str, marker: str, target: str) -> int:
    """Return the start offset of the one whole-line occurrence of *marker*.

    Raises:
        ManagedFileError: The marker is absent or appears more than once.
    """
    positions = _marker_line_positions(text, marker)
    if len(positions) == 0:
        raise ManagedFileError(
            f"Managed-block target {target!r} is missing its marker {marker!r}. "
            "Refusing to overwrite the file."
        )
    if len(positions) > 1:
        raise ManagedFileError(
            f"Managed-block target {target!r} carries {len(positions)} copies of "
            f"the marker {marker!r}; exactly one is supported. Refusing to overwrite "
            "the file."
        )
    return positions[0]


def _block_bounds(text: str, block: ManagedBlock) -> tuple[int, int]:
    """Return ``(after_begin, end_start)``, the text offsets that bound the body.

    ``after_begin`` is just past the begin-marker line, and ``end_start`` is where
    the end-marker line starts. Both index the decoded text, not its utf-8 bytes.

    Raises:
        ManagedFileError: A marker is malformed, or the end marker comes before
            the begin marker.
    """
    begin_pos = _find_unique_marker(text, block.begin_marker, block.target)
    end_pos = _find_unique_marker(text, block.end_marker, block.target)
    if end_pos < begin_pos:
        raise ManagedFileError(
            f"Managed-block target {block.target!r} has its end marker before "
            "its begin marker. Refusing to overwrite the file."
        )
    return begin_pos + len(block.begin_marker), end_pos


def _extract_block_body(text: str, block: ManagedBlock) -> str:
    """Return the body between the markers without its framing newlines.

    The writer puts one newline after the begin marker and one before the end
    marker. Removing at most one of each recovers the body it wrote.
    """
    after_begin, end_start = _block_bounds(text, block)
    raw = text[after_begin:end_start]
    raw = raw.removeprefix("\n")
    raw = raw.removesuffix("\n")
    return raw


def _merge_block(text: str, block: ManagedBlock) -> str:
    after_begin, end_start = _block_bounds(text, block)
    before = text[:after_begin]
    after = text[end_start:]
    return f"{before}\n{block.body}\n{after}"


def _create_block(block: ManagedBlock) -> str:
    return f"{block.begin_marker}\n{block.body}\n{block.end_marker}\n"


def _parse_json_object(text: str, target: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManagedFileError(
            f"Managed-JSON-keys target {target!r} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise ManagedFileError(
            f"Managed-JSON-keys target {target!r} must be a JSON object, "
            f"got {type(data).__name__}."
        )
    return data


def _json_slice_input(source: Mapping[str, Any], keys: tuple[str, ...]) -> str:
    """Return the hash input for the managed *keys* of *source*, absent keys included.

    Each key gives ``[key, present, value]``. ``dict.get`` returns ``None`` both for
    an absent key and for a key set to ``null``. Without ``present``, adding a key
    whose value is ``null`` would read as no change, and the diff would miss a user
    deleting a managed key. The keys are sorted, so the disk and new slices compare
    whatever their order.
    """
    return _canonical_json(
        [[key, key in source, source.get(key)] for key in sorted(keys)]
    )


def _walk_to_object(
    disk: dict[str, Any], path: tuple[str, ...], target: str
) -> dict[str, Any] | None:
    """Return the object at *path* in *disk*, or ``None`` when a segment is absent.

    Raises:
        ManagedFileError: A segment is present but is not a JSON object, such as
            ``mcpServers`` set to a string, an array or ``null``. A merge never
            overwrites that value.
    """
    node: dict[str, Any] = disk
    for depth, segment in enumerate(path):
        if segment not in node:
            return None
        child = node[segment]
        if not isinstance(child, dict):
            walked = ".".join(path[: depth + 1])
            raise ManagedFileError(
                f"Managed-JSON-keys target {target!r} has {walked!r} set to a "
                f"{type(child).__name__}, but the managed key-path needs it to be a "
                "JSON object. Refusing to overwrite it."
            )
        node = child
    return node


def _json_disk_slice(disk: dict[str, Any], managed: ManagedJsonKeys) -> str:
    """Return the hash input for the managed keys on disk at ``managed.path``.

    An absent path counts as an empty object, so every managed key reads as absent.
    """
    sub = _walk_to_object(disk, managed.path, managed.target)
    source: Mapping[str, Any] = sub if sub is not None else {}
    return _json_slice_input(source, managed.managed_keys)


def _json_disk_keys_absent(disk: dict[str, Any], managed: ManagedJsonKeys) -> bool:
    """Return ``True`` when every managed key is absent at ``managed.path``.

    A first install onto such a file is then a safe add. When a managed key is
    present but edited by hand, the result is ``False``, and the diff reports a
    conflict.
    """
    sub = _walk_to_object(disk, managed.path, managed.target)
    source: Mapping[str, Any] = sub if sub is not None else {}
    return all(key not in source for key in managed.managed_keys)


def _json_new_slice(managed: ManagedJsonKeys) -> str:
    return _json_slice_input(managed.data, managed.managed_keys)


def _merge_json(disk: dict[str, Any], managed: ManagedJsonKeys) -> str:
    """Set the managed keys in a copy of *disk* at ``managed.path`` and render it.

    A missing segment becomes an empty object. Every other key and sibling stays.
    An empty path merges at the top level. The output has a two-space
    indent, sorted keys and a trailing newline.

    Raises:
        ManagedFileError: A path segment exists but is not a JSON object.
    """
    merged = copy.deepcopy(disk)
    node = merged
    for depth, segment in enumerate(managed.path):
        if segment not in node:
            node[segment] = {}
        elif not isinstance(node[segment], dict):
            walked = ".".join(managed.path[: depth + 1])
            raise ManagedFileError(
                f"Managed-JSON-keys target {managed.target!r} has {walked!r} set to "
                f"a {type(node[segment]).__name__}, but the managed key-path needs it "
                "to be a JSON object. Refusing to overwrite it."
            )
        node = node[segment]
    node.update(managed.data)
    return json.dumps(merged, indent=2, sort_keys=True) + "\n"


def _create_json(managed: ManagedJsonKeys) -> str:
    """Render a new file that holds only the managed keys, nested under the path."""
    obj: dict[str, Any] = dict(managed.data)
    for segment in reversed(managed.path):
        obj = {segment: obj}
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def _decide(
    disk_slice_hash: str,
    state_slice_hash: str | None,
    new_slice_hash: str,
    version_match: bool,
    *,
    disk_keys_absent: bool = False,
) -> ApplyStatus:
    """Classify a re-apply over an existing target from its slice hashes.

    The result is ``NO_CHANGE`` when the disk slice equals the new slice and the
    version matches. The result is ``UPDATE`` when the disk slice equals
    ``state_slice_hash``. That slice is unchanged since the last apply.
    The result is also ``UPDATE`` when the disk slice already equals the new
    slice. Otherwise the user edited the slice to content the
    render does not produce, and the result is ``CONFLICT``. A
    ``state_slice_hash`` of ``None`` means the target has no state entry.

    ``disk_keys_absent`` marks a JSON-keys target whose managed keys are all
    absent on disk. With no state entry, that is a first install onto an existing
    file, and the result is ``UPDATE``. With a state entry, the user deleted the
    keys, and the result is ``CONFLICT``.
    """
    if disk_slice_hash == new_slice_hash and version_match:
        return ApplyStatus.NO_CHANGE
    if state_slice_hash is not None and disk_slice_hash == state_slice_hash:
        return ApplyStatus.UPDATE
    if disk_slice_hash == new_slice_hash:
        return ApplyStatus.UPDATE
    if disk_keys_absent and state_slice_hash is None:
        return ApplyStatus.UPDATE
    return ApplyStatus.CONFLICT


def _resolve_target(root: Path, target: str) -> Path:
    """Return ``root / target``, refusing a target that leaves *root*.

    A target must be a non-empty relative path that stays under *root* once
    resolved. The ``/`` operator drops *root* when *target* is absolute, such as
    ``/etc/passwd``. A
    ``..`` segment or a symlinked parent directory resolves to a path outside the
    root. Without the check, an update
    could read and write anywhere on the filesystem.
    :func:`~protean.scaffold.apply.apply_plan` runs the same checks for a create.
    This check runs for an update too, before anything is read.

    The returned path is unresolved, so the symlink check in
    :func:`diff_managed_file` still sees a symlink in the last component.
    """
    if not target:
        raise ManagedFileError("Managed-file target must be a non-empty path.")
    candidate = Path(target)
    # A Windows drive-relative path (``C:file.json``) is not absolute, and
    # ``drive`` catches it.
    if candidate.is_absolute() or candidate.drive:
        raise ManagedFileError(
            f"Managed file refuses an absolute target: {target!r}. A target must be "
            "relative to the project root."
        )
    if not (root / candidate).resolve().is_relative_to(root.resolve()):
        raise ManagedFileError(
            f"Managed file refuses a target outside the project root: {target!r}. "
            "A target must stay under the project."
        )
    return root / candidate


def diff_managed_file(
    project_root: Path | str, managed_file: ManagedFile
) -> ApplyResult:
    """Return what applying *managed_file* would do, without touching disk.

    The diff compares the file on disk with the state file and the new render. For
    a write, the result carries the merged content and its hashes. It changes
    nothing, as :func:`~protean.scaffold.manifest.check_manifest_drift` does.

    Raises:
        ManagedFileError: The target leaves the project root, or the target, the
            state directory or the state file is a symlink. The target cannot be
            read, or a managed-block target has a malformed marker. A JSON-keys
            target, or a key-path segment on disk, is not a JSON object. The state
            file is corrupt.
    """
    root = Path(project_root)
    target_path = _resolve_target(root, managed_file.target)
    # ``load_state`` raises ValueError for its direct callers. The managed-file API
    # documents a corrupt state file as ManagedFileError.
    try:
        state = load_state(root)
    except ValueError as exc:
        raise ManagedFileError(str(exc)) from exc
    entry = state.entries.get(managed_file.target)

    new_slice, create_content = _render(managed_file)
    new_slice_hash = _hash_text(new_slice)

    if target_path.is_symlink():
        raise ManagedFileError(
            f"Target {managed_file.target!r} is a symlink. Refusing to write onto "
            "it: an update would replace the link with a regular file and leave "
            "the link's target behind."
        )

    if not target_path.exists():
        return ApplyResult(
            target=managed_file.target,
            status=ApplyStatus.CREATE,
            version=managed_file.version,
            slice_hash=new_slice_hash,
            content=create_content,
            file_hash=_hash_text(create_content),
            outside_modified=False,
        )

    disk_content = _read_target(target_path, managed_file.target)
    disk_slice, merged, disk_keys_absent = _merge_with_disk(disk_content, managed_file)

    disk_slice_hash = _hash_text(disk_slice)
    version_match = entry is not None and entry.version == managed_file.version
    state_slice_hash = entry.slice_hash if entry is not None else None
    # When the file hash changed and the slice hash did not, the user edited only
    # outside the managed block.
    outside_modified = (
        entry is not None
        and entry.file_hash != _hash_text(disk_content)
        and disk_slice_hash == entry.slice_hash
    )

    status = _decide(
        disk_slice_hash,
        state_slice_hash,
        new_slice_hash,
        version_match,
        disk_keys_absent=disk_keys_absent,
    )
    writes = status is ApplyStatus.UPDATE
    return ApplyResult(
        target=managed_file.target,
        status=status,
        version=managed_file.version,
        slice_hash=new_slice_hash,
        content=merged if writes else None,
        file_hash=_hash_text(merged) if writes else None,
        outside_modified=outside_modified,
    )


def _render(managed_file: ManagedFile) -> tuple[str, str]:
    """Return the rendered managed slice and the content of a new file."""
    if isinstance(managed_file, ManagedBlock):
        return managed_file.body, _create_block(managed_file)
    if isinstance(managed_file, ManagedWholeFile):
        return managed_file.body, managed_file.body
    return _json_new_slice(managed_file), _create_json(managed_file)


def _read_target(target_path: Path, target: str) -> str:
    try:
        return target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ManagedFileError(
            f"Target {target!r} is not valid utf-8: {exc}. Refusing to overwrite it."
        ) from exc
    except OSError as exc:
        raise ManagedFileError(
            f"Could not read target {target!r}: {exc}. Refusing to overwrite it."
        ) from exc


def _merge_with_disk(
    disk_content: str, managed_file: ManagedFile
) -> tuple[str, str, bool]:
    """Return the disk slice, the merged file and whether every managed key is absent.

    The third value is ``True`` only for a managed-JSON-keys target with every
    managed key absent on disk.
    """
    if isinstance(managed_file, ManagedBlock):
        return (
            _extract_block_body(disk_content, managed_file),
            _merge_block(disk_content, managed_file),
            False,
        )
    if isinstance(managed_file, ManagedWholeFile):
        return disk_content, managed_file.body, False
    disk = _parse_json_object(disk_content, managed_file.target)
    return (
        _json_disk_slice(disk, managed_file),
        _merge_json(disk, managed_file),
        _json_disk_keys_absent(disk, managed_file),
    )


def apply_managed_file(
    project_root: Path | str, managed_file: ManagedFile
) -> ApplyResult:
    """Apply *managed_file* under *project_root*, idempotently.

    The apply runs :func:`diff_managed_file` and acts on its status. ``CONFLICT``
    writes nothing and raises. ``NO_CHANGE`` writes nothing, not even the state
    file. ``CREATE`` and ``UPDATE`` write the file and then record its state entry,
    so a failed write leaves the state entry on its previous version.

    Returns:
        The :class:`ApplyResult` from the diff.

    Raises:
        ManagedFileConflict: The managed part of the file was edited by hand.
        ManagedFileError: For the failures :func:`diff_managed_file` lists, and
            when writing the file or its state entry fails.
    """
    root = Path(project_root)
    result = diff_managed_file(root, managed_file)

    if result.status is ApplyStatus.CONFLICT:
        if isinstance(managed_file, ManagedBlock):
            managed = managed_file.block_id
        elif isinstance(managed_file, ManagedWholeFile):
            managed = "the whole file"
        else:
            managed = ", ".join(managed_file.managed_keys)
        raise ManagedFileConflict(target=managed_file.target, managed=managed)

    if result.status is ApplyStatus.NO_CHANGE:
        return result

    # Narrows the type for mypy. CONFLICT and NO_CHANGE, the statuses without
    # content, have already returned.
    assert result.content is not None and result.file_hash is not None

    # A caller of the public API handles one exception family, so ApplyError and
    # OSError become ManagedFileError. A ManagedFileError raised inside, such as for
    # a symlinked target or state path, is not an OSError and passes through.
    try:
        if result.status is ApplyStatus.CREATE:
            plan = ChangePlan(
                operations=(
                    CreateFileOperation(
                        path=managed_file.target,
                        content=result.content,
                        ownership=OWNERSHIP_GENERATED,
                    ),
                )
            )
            apply_plan(str(root), plan)
        else:
            _atomic_write(_resolve_target(root, managed_file.target), result.content)

        _record_state(
            root,
            managed_file.target,
            FileStateEntry(
                version=result.version,
                file_hash=result.file_hash,
                slice_hash=result.slice_hash,
            ),
        )
    except (ApplyError, OSError) as exc:
        raise ManagedFileError(
            f"Could not write managed file for {managed_file.target!r}: {exc}."
        ) from exc
    return result


def _detect_newline(path: Path) -> str:
    """Return the newline sequence *path* already uses, or LF when it has none.

    The function reads only the first line ending. The files the writer manages use
    one line ending throughout. A missing or unreadable file gives LF, because the
    writer's own rendering is LF.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(_NEWLINE_SNIFF_BYTES)
    except OSError:
        return "\n"
    index = head.find(b"\n")
    if index > 0 and head[index - 1 : index] == b"\r":
        return "\r\n"
    return "\n"


def _umask_mode(base: int) -> int:
    """Return *base* masked by the process umask, the mode a normal write gets.

    Reading the umask means setting it and restoring it at once. This runs on the
    single-threaded CLI scaffold path, so the brief window is safe.
    """
    current = os.umask(0)
    os.umask(current)
    return base & ~current


def _atomic_write(path: Path, content: str) -> None:
    """Write *content* to *path* through a sibling temp file and a rename.

    ``os.replace`` is atomic within a filesystem, so a failed write leaves the
    prior file intact. :func:`tempfile.mkstemp` gives the temp sibling a unique
    name and creates it exclusively. A fixed name would overwrite and then delete
    any file a user or another tool left at that path.

    *content* has LF line endings, and the write keeps the line ending the file
    already uses. A default text write would use the platform's line ending. On
    Windows, that changes every line in the file, outside the managed block too.
    """
    newline = _detect_newline(path)
    mode = path.stat().st_mode if path.exists() else None
    handle_fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f"{path.name}.", suffix=".dx-tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(content)
        # ``mkstemp`` creates the file at 0600, narrower than the umask-respecting
        # ``write_text`` the rest of the scaffold uses. An update keeps the target's
        # permissions. A new file gets the mode the user's umask allows.
        os.chmod(tmp, stat.S_IMODE(mode) if mode is not None else _umask_mode(0o666))
        os.replace(tmp, path)
    finally:
        # A failed write or replace must not leave the temp file behind. After a
        # successful replace, ``tmp`` no longer exists.
        tmp.unlink(missing_ok=True)


def _resolve_state_path(project_root: Path) -> Path:
    """Return the state file path, refusing a symlinked state directory or file.

    A symlink there would let a read or write follow the link outside the project
    tree, as a symlinked target would. The check runs before the path is read,
    written or treated as absent.
    """
    state_dir = project_root / _STATE_DIR
    if _is_symlink(state_dir):
        raise ManagedFileError(
            f"State directory {state_dir} is a symlink; refusing to follow it "
            "outside the project tree."
        )
    state_path = state_dir / _STATE_FILENAME
    if _is_symlink(state_path):
        raise ManagedFileError(
            f"State file {state_path} is a symlink; refusing to follow it outside "
            "the project tree."
        )
    return state_path


def _is_symlink(path: Path) -> bool:
    """Return whether *path* is a symlink, answering ``False`` for an unreadable parent.

    ``Path.is_symlink()`` needs search permission on the parent directory. On an
    unreadable parent it raises ``PermissionError`` on Python 3.11 through 3.13,
    and Python 3.14 returns ``False``. Answering ``False`` on every version lets
    the later read or write fail with the real environment error. An unreadable
    ``.protean`` then makes :func:`load_state` raise ``ValueError``, which wraps
    the ``OSError``.
    """
    try:
        return path.is_symlink()
    except OSError:
        return False


def load_state(project_root: Path | str) -> ManagedFileState:
    """Load the state file from ``<project_root>/.protean/dx-state.json``.

    Returns:
        The state, or an empty :class:`ManagedFileState` when the file is absent,
        as on a first apply.

    Raises:
        ValueError: The file exists but cannot be read (an unreadable file or
            directory included), is not valid JSON, or does not have the state
            shape (an unknown ``state_version`` included).
        ManagedFileError: The state directory or state file is a symlink.
    """
    state_path = _resolve_state_path(Path(project_root))
    # ``Path.exists()`` returns False for an unreadable ``.protean`` directory, so
    # an unreadable state file would read as absent, and every recorded target
    # would count as never installed. Only FileNotFoundError means absent.
    try:
        content = state_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ManagedFileState()
    except UnicodeDecodeError as exc:
        raise ValueError(f"State file {state_path} is not valid utf-8: {exc}") from exc
    except OSError as exc:
        raise ValueError(f"Could not read {state_path}: {exc}") from exc
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {state_path}: {exc}") from exc
    try:
        return ManagedFileState.from_dict(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Malformed state file in {state_path}: {exc}") from exc


def _record_state(project_root: Path, target: str, entry: FileStateEntry) -> None:
    """Set *target*'s entry in the state file and write the file.

    The file has sorted keys and a trailing newline, the same style as the
    manifest.
    """
    state = load_state(project_root).with_entry(target, entry)
    # Check for a symlink again before the write, so the write cannot follow a link
    # out of the project tree.
    state_path = _resolve_state_path(project_root)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    # A crash during a plain write could corrupt the state file and make every
    # later apply fail to load it.
    _atomic_write(
        state_path,
        json.dumps(state.to_dict(), indent=2, sort_keys=True) + "\n",
    )

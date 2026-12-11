"""The sandbox directory an eval run writes a project into."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

__all__ = ["Workspace", "WorkspaceError"]


class WorkspaceError(Exception):
    """A file operation the workspace does not allow."""


@dataclass
class Workspace:
    """A sandbox directory and the set of files written into it.

    Every path resolves relative to the root and is rejected if it escapes.
    *root* must be an existing directory and is resolved once at construction.
    Path checks and the verify subprocess then share one symlink-free base, which
    a later change of the current directory cannot move. Only :meth:`write` adds
    to the written set, so the project hash covers exactly the files written
    through the workspace.
    """

    root: Path
    _written: set[str] = field(default_factory=set, init=False, repr=False)

    def __post_init__(self) -> None:
        resolved = Path(self.root).resolve()
        if not resolved.is_dir():
            raise WorkspaceError(f"workspace root is not a directory: {self.root}")
        self.root = resolved

    def _resolve(self, rel: str, *, allow_root: bool = False) -> Path:
        r"""Resolve a workspace-relative path and reject one that escapes the root.

        *allow_root* permits the root itself, for ``list_dir(".")``.

        Tool paths are POSIX on every OS. A backslash is a separator, and a Windows
        drive or UNC prefix is rejected. Without this rule, ``src\pkg\domain.py``
        would nest directories on Windows and name one file on POSIX. A transcript
        would then replay a different tree on each machine.

        A non-string path raises :class:`WorkspaceError` in place of
        ``AttributeError``, so a schema-invalid tool input becomes agent feedback
        and the run continues.
        """
        if not isinstance(rel, str):
            raise WorkspaceError(f"path must be a string, got {type(rel).__name__}")
        # A NUL byte reaches the filesystem as a ValueError, which the tool layer
        # does not turn into feedback.
        if "\x00" in rel:
            raise WorkspaceError(f"path contains a NUL byte: {rel!r}")
        normalized = rel.strip().replace("\\", "/")
        # The POSIX flavour catches a leading "/" (and a "//server/share" UNC
        # path, once its backslashes are normalized). The Windows flavour
        # catches a drive prefix, which POSIX `Path` would otherwise read as an
        # ordinary directory named "C:".
        if PurePosixPath(normalized).is_absolute() or PureWindowsPath(normalized).drive:
            raise WorkspaceError(f"path must be relative to the workspace: {rel!r}")
        target = (self.root / normalized).resolve()
        if target == self.root:
            if allow_root:
                return target
            raise WorkspaceError(f"path resolves to the workspace root: {rel!r}")
        if self.root not in target.parents:
            raise WorkspaceError(f"path escapes the workspace: {rel!r}")
        return target

    def _relpath(self, target: Path) -> str:
        return target.relative_to(self.root).as_posix()

    def write(self, rel: str, content: str) -> str:
        """Write *content* to *rel*, track it and return its relative POSIX path.

        A non-string *content* raises :class:`WorkspaceError`, so a schema-invalid
        tool input becomes agent feedback and the run continues.
        """
        if not isinstance(content, str):
            raise WorkspaceError(
                f"content must be a string, got {type(content).__name__}"
            )
        target = self._resolve(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        # newline="" skips platform newline translation, so a transcript recorded
        # on one OS hashes the same on replay on another.
        target.write_text(content, encoding="utf-8", newline="")
        relpath = self._relpath(target)
        self._written.add(relpath)
        return relpath

    def read(self, rel: str) -> str:
        """Return the text of *rel*.

        A missing file raises :class:`WorkspaceError`, and so does non-UTF-8 content
        such as a ``.pyc`` byproduct. A bad ``read_file`` then becomes agent
        feedback. ``UnicodeDecodeError`` is a ``ValueError``, which the tool layer
        does not catch.
        """
        target = self._resolve(rel)
        if not target.is_file():
            raise WorkspaceError(f"no such file in the workspace: {rel!r}")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise WorkspaceError(f"file is not UTF-8 text: {rel!r}") from exc

    def list_dir(self, rel: str = ".") -> list[str]:
        """Return the sorted entries of directory *rel*.

        Directory entries end in ``/``, so a caller can tell them from files
        without a second stat.
        """
        target = self._resolve(rel, allow_root=True)
        if not target.is_dir():
            raise WorkspaceError(f"not a directory in the workspace: {rel!r}")
        entries = [
            f"{child.name}/" if child.is_dir() else child.name
            for child in target.iterdir()
        ]
        return sorted(entries)

    def project_hash(self) -> str:
        """Return a stable hash of the files written through :meth:`write`.

        Verify's init and tests stages write ``__pycache__`` and other byproducts
        into the tree. The hash covers only the written files, so it depends only on
        the agent's ``write_file`` calls. A replay of the same turns gives the same
        hash. A written file deleted out of band is skipped. The ``sha256:`` prefix
        names the algorithm in the stored transcript.
        """
        lines: list[str] = []
        for relpath in sorted(self._written):
            path = self.root / relpath
            if not path.is_file():
                continue
            # write() never creates a symlink. A generated test can still replace a
            # tracked path or a parent with a link to a host file, and that path then
            # resolves outside the root. The code skips such a path, so the hash
            # never reads data from outside the workspace.
            if not path.resolve().is_relative_to(self.root):
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(f"{relpath}\n{digest}")
        blob = "\n".join(lines).encode("utf-8")
        return "sha256:" + hashlib.sha256(blob).hexdigest()

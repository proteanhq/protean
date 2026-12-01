"""A function that loads an IR file from a git commit."""

from __future__ import annotations

import json
import subprocess
from pathlib import PurePosixPath
from typing import Any, cast

__all__ = ["GitError", "load_ir_from_commit"]


class GitError(Exception):
    """Raised when a git operation fails."""


def load_ir_from_commit(
    commit: str,
    path: str = ".protean/ir.json",
) -> dict[str, Any]:
    """Return the IR in a JSON file at a git commit, read with ``git show`` and no checkout.

    Args:
        commit: A git commit reference, such as a branch name, a tag, a SHA,
            ``HEAD`` or ``HEAD~1``.
        path: The IR file's path relative to the repository root.

    Raises:
        GitError: If git is not on ``PATH``, the git command fails (unknown
            commit, file missing at that commit, not a git repository), or
            the file is not UTF-8 text, not valid JSON, or not a JSON object.
    """
    # ``git show`` expects a POSIX path on every platform.
    posix_path = PurePosixPath(path).as_posix()
    ref = f"{commit}:{posix_path}"
    try:
        result = subprocess.run(
            ["git", "show", ref],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    except FileNotFoundError as exc:
        raise GitError("git is not installed or not found on PATH") from exc
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip()
        raise GitError(
            f"Failed to load '{posix_path}' from commit '{commit}': {stderr}"
        ) from exc
    except UnicodeDecodeError as exc:
        raise GitError(
            f"'{posix_path}' at commit '{commit}' is not UTF-8 text: {exc}"
        ) from exc

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise GitError(
            f"Invalid JSON in '{posix_path}' at commit '{commit}': {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise GitError(f"'{posix_path}' at commit '{commit}' is not a JSON object")

    # ``json.loads`` returns ``Any``, and the check above narrows it to a dict.
    return cast("dict[str, Any]", data)

"""Write agent guidance files into a project for the ``protean dx`` commands.

:mod:`protean.dx.managed_files` writes the files into a user's project. A
rewrite keeps the user's own edits. :mod:`protean.dx.pack` holds the guidance
that the files carry, as package data. The package is internal to the
``protean dx`` commands. Importing it has no side effects and adds nothing to
top-level ``protean``.
"""

from __future__ import annotations

from protean.dx.managed_files import (
    STATE_VERSION,
    ApplyResult,
    ApplyStatus,
    FileStateEntry,
    ManagedBlock,
    ManagedFile,
    ManagedFileConflict,
    ManagedFileError,
    ManagedFileState,
    ManagedJsonKeys,
    ManagedWholeFile,
    MergeMode,
    apply_managed_file,
    diff_managed_file,
    load_state,
)
from protean.dx.pack import (
    AGENTS_SOURCE,
    PACK_VERSION,
    SKILL_FILE,
    SKILLS_DIR,
    diagnostic_code_skills,
    iter_skills,
    load_agents_source,
    pack_files,
    read_pack_text,
    skill_diagnostic_codes,
)

__all__ = [
    "AGENTS_SOURCE",
    "PACK_VERSION",
    "SKILLS_DIR",
    "SKILL_FILE",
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
    "diagnostic_code_skills",
    "diff_managed_file",
    "iter_skills",
    "load_agents_source",
    "load_state",
    "pack_files",
    "read_pack_text",
    "skill_diagnostic_codes",
]

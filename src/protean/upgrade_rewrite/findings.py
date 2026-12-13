"""The finding codes and titles of the old-form checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from protean.upgrade import UpgradeFinding

OLD_DECORATOR = "OLD_DECORATOR"
OLD_KIND_CALL = "OLD_KIND_CALL"
OLD_BASE_NAME = "OLD_BASE_NAME"
OLD_REGISTER_OPTIONS = "OLD_REGISTER_OPTIONS"
OLD_REGISTER_IN_FOLDER = "OLD_REGISTER_IN_FOLDER"
OLD_REGISTER_DATABASE_MODEL = "OLD_REGISTER_DATABASE_MODEL"
SYNTAX_ERROR = "SYNTAX_ERROR"

TITLES = {
    OLD_DECORATOR: "Element declared with a removed decorator",
    OLD_KIND_CALL: "Element registered by calling a removed decorator method",
    OLD_BASE_NAME: "Removed `Base*` name in use",
    OLD_REGISTER_OPTIONS: "Element options passed to `register()`",
    OLD_REGISTER_IN_FOLDER: (
        "Element registered with `register()` inside its domain's folder"
    ),
    OLD_REGISTER_DATABASE_MODEL: (
        "Database model registered with the removed `register_database_model()`"
    ),
    SYNTAX_ERROR: "File that Python cannot parse",
}

SYNTAX_ERROR_REMEDIATION = "Fix the syntax error, then run `protean upgrade` again."

_LINE_BREAK = re.compile(r"(?:\r\n|\r|\n)[ \t]*")


@dataclass(frozen=True)
class OldForm:
    """One old form in a file: the finding, and whether the rewrite leaves it."""

    finding: UpgradeFinding
    left: bool

    @property
    def line(self) -> str:
        """Return the text line ``<file>:<line>: <CODE> <fix>``."""
        f = self.finding
        fix = f.detail if f.code == SYNTAX_ERROR else f.remediation
        return f"{f.element}: {f.code} {_LINE_BREAK.sub(' ', fix)}"


def display_path(path: Path) -> str:
    """Return ``path`` relative to the working directory, or absolute outside it."""
    absolute = path.absolute()
    try:
        return str(absolute.relative_to(Path.cwd()))
    except ValueError:
        return str(absolute)


def old_form(
    code: str,
    path: Path,
    line: int,
    *,
    detail: str,
    remediation: str,
    left: bool = False,
) -> OldForm:
    return OldForm(
        UpgradeFinding(
            code=code,
            level="warning",
            title=TITLES[code],
            detail=detail,
            remediation=remediation,
            element=f"{display_path(path)}:{line}",
        ),
        left=left,
    )


def syntax_error(path: Path, exc: SyntaxError) -> OldForm:
    return old_form(
        SYNTAX_ERROR,
        path,
        exc.lineno or 1,
        detail=exc.msg or str(exc),
        remediation=SYNTAX_ERROR_REMEDIATION,
        left=True,
    )

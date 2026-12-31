"""Find and rewrite the old forms that ``protean upgrade`` handles.

The command reads source text and imports none of it. Each pass in
:data:`PASSES` takes one parsed module and returns edits, findings and import
changes. The field form runs first, because the class form reads which field
statements it replaces. The report lists the findings of each pass in the order of
:data:`PASSES`.
"""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

from protean.upgrade_rewrite.child_methods import ChildMethodPass
from protean.upgrade_rewrite.class_form import (
    ClassFormPass,
    ModuleContext,
    unused_domain_imports,
)
from protean.upgrade_rewrite.computed_fields import ComputedFieldPass
from protean.upgrade_rewrite.field_form import FieldFormPass
from protean.upgrade_rewrite.findings import (
    OldForm,
    display_path,
    syntax_error,
    unreadable,
)
from protean.upgrade_rewrite.imports import (
    ImportChanges,
    first_uses,
    import_edits,
    require_late_imports,
)
from protean.upgrade_rewrite.leftover_imports import leftover_uses
from protean.upgrade_rewrite.model_report import model_notes
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.report_rules import ReportPass
from protean.upgrade_rewrite.scope import load_project
from protean.upgrade_rewrite.source import Edit, SourceFile, write_source

__all__ = [
    "PASSES",
    "FileResult",
    "OldForm",
    "RewritePass",
    "WriteError",
    "scan",
    "write",
]


class RewritePass(Protocol):
    """One rewrite the command applies to each module."""

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return the edits, old forms and import changes for ``module``."""
        ...


PASSES: list[RewritePass] = [
    ClassFormPass(),
    ComputedFieldPass(),
    FieldFormPass(),
    ChildMethodPass(),
    ReportPass(),
]


@dataclass
class FileResult:
    """The old forms of one file and its text after the rewrite."""

    path: Path
    source: SourceFile | None
    forms: list[OldForm] = field(default_factory=list)
    rewritten: str | None = None
    # The rewritten text failed the compile check, so the file keeps its old text.
    broken: bool = False

    @property
    def changed(self) -> bool:
        """Return whether the rewrite changes the text of the file."""
        return self.source is not None and self.rewritten not in (
            None,
            self.source.text,
        )

    @property
    def left(self) -> list[OldForm]:
        """Return the old forms the command leaves unchanged."""
        return [form for form in self.forms if form.left]


def scan(target: Path) -> list[FileResult]:
    """Return the old forms of each ``.py`` file under ``target``, with its rewritten text.

    A file that Python cannot parse gives one ``SYNTAX_ERROR`` finding and no
    rewritten text. A file or folder that the command cannot read gives one
    ``UNREADABLE_PATH`` finding. A file keeps its text, and each of its
    old forms is listed as left, when the rewritten text does not parse. The same holds
    when the rewritten text does not compile and the old text did. A stored name that
    would move into or out of such a file also stays where it is.
    """
    blocked: set[Path] = set()
    while True:
        project = load_project(target)
        project.blocked = set(blocked)
        results = _scan(project)
        failed = {result.path for result in results if result.broken} - blocked
        if not failed or project.moves is None:
            return results
        blocked |= failed


def _scan(project: Project) -> list[FileResult]:
    """Run the passes once over each target file of ``project``."""
    results = [
        FileResult(folder, None, [unreadable(folder, exc, folder=True)])
        for folder, exc in project.unreadable
    ]
    for path in project.targets:
        parsed = project.parse(path)
        if isinstance(parsed.error, OSError):
            results.append(FileResult(path, None, [unreadable(path, parsed.error)]))
            continue
        if parsed.source is None:
            error = parsed.error or SyntaxError("the file cannot be read")
            results.append(FileResult(path, None, [syntax_error(path, error)]))
            continue
        result = FileResult(path, parsed.source)
        edits: list[Edit] = []
        changes = ImportChanges()
        module = ModuleContext(parsed.source, project)
        # The class form reads the spans that the field form writes over.
        outcomes = []
        for rewrite_pass in reversed(PASSES):
            outcomes.append(rewrite_pass.run(module))
            module.added.extend(outcomes[-1][2])
        for pass_edits, forms, pass_changes in reversed(outcomes):
            edits.extend(pass_edits)
            result.forms.extend(forms)
            changes.extend(pass_changes)
        # A name that one pass stops using can be read in the text of another.
        changes.unused.update(unused_domain_imports(module, edits))
        # An import comes before a class that a pass inserts at the same place.
        require_late_imports(parsed.source, module.scope, edits, changes)
        uses = first_uses(parsed.source, edits)
        edits = [*import_edits(parsed.source, changes, uses), *edits]
        result.forms.extend(model_notes(module))
        if edits:
            edits = parsed.source.keep_lines_before_insertions(edits)
            result.rewritten = parsed.source.apply(edits)
            _check_compiles(result)
        result.forms.extend(leftover_uses(module, result.rewritten, result.forms))
        results.append(result)
    return results


def _check_compiles(result: FileResult) -> None:
    """Leave old forms when Python refuses the rewrite, and drop each note on it."""
    exc = _refusal(result.rewritten or "")
    # Python can refuse the old text for a reason that the rewrite keeps, such as a
    # ``return`` outside a function.
    if exc is not None and not (
        _parses(result.rewritten or "")
        and result.source is not None
        and _refusal(result.source.text) is not None
    ):
        reason = (
            "Left unchanged: the rewritten file would not compile "
            f"({exc.msg}, line {exc.lineno}). Rewrite this form by hand."
        )
        result.rewritten = None
        result.broken = True
        result.forms = [
            form
            if form.left or form.unwritten
            else replace(
                form, left=True, finding=replace(form.finding, remediation=reason)
            )
            for form in result.forms
            if not form.behaviour or form.unwritten
        ]


def _refusal(text: str) -> SyntaxError | None:
    """Return the error that Python raises when it compiles ``text``, or ``None``."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "<rewritten>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        return exc
    return None


def _parses(text: str) -> bool:
    try:
        ast.parse(text)
    except SyntaxError:
        return False
    return True


class WriteError(Exception):
    """A file that the command cannot write, with the state it left the project in."""


def write(results: list[FileResult]) -> list[FileResult]:
    """Write each changed file and return the results of the files written.

    Raises:
        WriteError: The command cannot write one of the files. Every file then has
            its old text, except each one that the message names.
    """
    changed = [result for result in results if result.changed]
    for result in changed:
        assert result.source is not None and result.rewritten is not None
        try:
            result.rewritten.encode(result.source.encoding)
            with result.path.open("r+b"):
                pass
        except (OSError, UnicodeEncodeError) as exc:
            raise WriteError(_unwritten(result, exc, [])) from exc
    old: list[tuple[Path, bytes]] = []
    for result in changed:
        assert result.source is not None and result.rewritten is not None
        try:
            old.append((result.path, result.path.read_bytes()))
            write_source(result.source, result.rewritten)
        except OSError as exc:
            raise WriteError(_unwritten(result, exc, _restore(old))) from exc
    return changed


def _restore(old: list[tuple[Path, bytes]]) -> list[Path]:
    """Write the old bytes back and return each file that does not take them."""
    failed = []
    for path, content in old:
        try:
            path.write_bytes(content)
        except OSError:
            failed.append(path)
    return failed


def _unwritten(
    result: FileResult, error: OSError | UnicodeEncodeError, changed: list[Path]
) -> str:
    kept = "The project keeps its old text."
    if changed:
        names = ", ".join(display_path(path) for path in changed)
        kept = f"Restore these files before you run the command again: {names}."
    reason = (error.strerror if isinstance(error, OSError) else None) or error
    return f"Cannot write {display_path(result.path)}: {reason}. {kept}"

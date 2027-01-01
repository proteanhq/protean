"""Report each use of a removed ``protean.fields`` name that a rewritten module still holds."""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_names import (
    FIELD_MODULES,
    GONE_MODULES,
    SUPPORTED,
    quoted_annotations,
    resolve_from,
)
from protean.upgrade_rewrite.findings import OldForm, guide, old_form
from protean.upgrade_rewrite.scope import FUNCTIONS

REMOVED = SUPPORTED | {"Field", "FieldBase"}
_MODULES = FIELD_MODULES | {"protean.fields.base"}
_FIELDS = "protean.fields"
_GUIDE = "the-type-named-field-functions-are-removed"
_COMPOUND = (*FUNCTIONS[:2], ast.ClassDef)

# An imported name: its module, its own name (empty for a plain ``import``), and whether
# the import is a statement of the module body.
_Key = tuple[str, str, bool]


def leftover_uses(
    module: ModuleContext, rewritten: str | None, forms: list[OldForm]
) -> list[OldForm]:
    """Return the findings for the removed names that stay in ``module``, sorted by line.

    An import statement gets at most one finding. It names each removed name that the
    statement imports, except a name whose every read a form left unchanged covers. Each
    read through a module imported at the top level, such as ``fields.HasMany``, gets its
    own finding, so one line can have several. A read through a star import gets one too,
    when every star import in ``module`` is from a module in ``_MODULES``. A read of an
    imported name gets none, because the finding of its import covers it.

    ``rewritten`` is the new text of the module, or ``None`` when it keeps its old text.
    ``forms`` holds the findings of the module. A read gets no finding when one of them,
    for a form left unchanged, covers it. A finding for a rewritten form covers no read.
    """
    return _Leftovers(module, rewritten, forms).run()


class _Leftovers:
    def __init__(
        self, module: ModuleContext, rewritten: str | None, forms: list[OldForm]
    ) -> None:
        self.module = module
        self.source = module.source
        self.spans = module.rewritten_fields if rewritten is not None else []
        self.tree = self.source.tree if rewritten is None else ast.parse(rewritten)
        self.listed = {_line(form) for form in forms if form.left}
        self.forms: list[OldForm] = []

    def run(self) -> list[OldForm]:
        reads = self._kept_reads()
        for place, node in reads:
            name = self._used_name(node)
            if name is not None and not self._is_listed(place):
                self._report(
                    place,
                    f"Left unchanged: `{name}` is removed from `{_FIELDS}`. Change this use by hand.",
                )
        kept = {(key, local) for _, key, local in _imports(self.tree)}
        stale: dict[ast.stmt, list[tuple[_Key, bool]]] = {}
        for statement, key, local in _imports(self.source.tree):
            uses = [
                place
                for place, node in reads
                if isinstance(node, ast.Name) and node.id == local
            ]
            if (key, local) in kept and not (uses and all(map(self._is_listed, uses))):
                stale.setdefault(statement, []).append((key, bool(uses)))
        for statement, names in stale.items():
            self._report(statement, _import_reason(names))
        return sorted(self.forms, key=_line)

    def _kept_reads(self) -> list[tuple[ast.expr, ast.expr]]:
        """Return each read that the rewrite keeps, after the expression that has its place.

        A read inside a rewritten statement counts when the new text holds more reads of
        that expression than the unchanged statements do.
        """
        outside: list[tuple[ast.expr, ast.expr]] = []
        inside: list[tuple[ast.expr, ast.expr]] = []
        for place, node in _reads(self.source.tree):
            at = self.source.start(place)
            within = any(start <= at < end for start, end in self.spans)
            (inside if within else outside).append((place, node))
        written = Counter(ast.unparse(node) for _, node in _reads(self.tree))
        written.subtract(ast.unparse(node) for _, node in outside)
        copied = []
        for place, node in inside:
            text = ast.unparse(node)
            if written[text] > 0:
                written[text] -= 1
                copied.append((place, node))
        return [*outside, *copied]

    def _used_name(self, node: ast.expr) -> str | None:
        """Return the removed name that ``node`` reads through a module or a star import."""
        if isinstance(node, ast.Name) and (
            node.id in self.module.scope.imported or self._other_star_import()
        ):
            return None
        return resolve_from(self.module, node, REMOVED, _MODULES)

    def _other_star_import(self) -> bool:
        return any(
            level or name not in _MODULES
            for name, level, _ in self.module.scope.star_imports
        )

    def _is_listed(self, node: ast.expr) -> bool:
        """Return whether a form left unchanged starts on the line of ``node``, or of an expression or simple statement around it."""
        around: ast.AST | None = node
        while around is not None and not isinstance(around, _COMPOUND):
            if getattr(around, "lineno", None) in self.listed:
                return True
            if isinstance(around, ast.stmt):
                return False
            around = self.source.parents.get(around)
        return False

    def _report(self, node: ast.stmt | ast.expr, reason: str) -> None:
        self.forms.append(
            old_form(
                codes.OLD_FIELD_IMPORT,
                self.source.path,
                node.lineno,
                detail=self.source.segment(node),
                remediation=f"{reason} {guide(_GUIDE)}",
                left=True,
            )
        )


def _imports(tree: ast.Module) -> Iterator[tuple[ast.stmt, _Key, str]]:
    """Yield each import of a removed name or module in ``tree``, with the name it binds."""
    top = set(map(id, tree.body))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for module, name, local in _removed_bindings(node):
                yield node, (module, name, id(node) in top), local


def _removed_bindings(
    node: ast.Import | ast.ImportFrom,
) -> Iterator[tuple[str, str, str]]:
    """Yield the module, the own name and the bound name of each removed import in ``node``."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name in GONE_MODULES:
                yield alias.name, "", alias.asname or alias.name.split(".")[0]
    elif not node.level:
        module = node.module or ""
        for alias in node.names:
            if _is_removed(module, alias.name):
                yield module, alias.name, alias.asname or alias.name


def _is_removed(module: str, name: str) -> bool:
    return (
        module in GONE_MODULES
        or f"{module}.{name}" in GONE_MODULES
        or (module in _MODULES and name in REMOVED)
    )


def _import_reason(names: list[tuple[_Key, bool]]) -> str:
    """Return the fix for one import statement, given its removed names and whether each has a use."""
    gone = dict.fromkeys(_removed_text(key) for key, _ in names)
    return f"Left unchanged: this import raises `ImportError`, because Protean 0.19 removes {', '.join(gone)}. {_import_fix(names)}"


def _import_fix(names: list[tuple[_Key, bool]]) -> str:
    used = {name for (_, name, _), has_use in names if has_use}
    if not used:
        return "Remove the import."
    if "auto" not in used:
        return "Change each use by hand, then remove the import."
    if used == {"auto"}:
        return f"Import `auto` from `{_FIELDS}`, then remove this import."
    return (
        f"Import `auto` from `{_FIELDS}` and change each other use by hand, "
        "then remove this import."
    )


def _removed_text(key: _Key) -> str:
    module, name, _ = key
    path = f"{module}.{name}" if name else module
    for gone in (module, path):
        if gone in GONE_MODULES:
            return f"the module `{gone}`"
    return f"`{name}`"


def _reads(tree: ast.Module) -> Iterator[tuple[ast.expr, ast.expr]]:
    """Yield each name or dotted name that ``tree`` reads, after the expression that has its place."""
    trees: list[tuple[ast.expr | None, ast.AST]] = [(None, tree)]
    trees += quoted_annotations(tree)
    for place, held in trees:
        for node in ast.walk(held):
            if isinstance(node, (ast.Name, ast.Attribute)) and not isinstance(
                node.ctx, ast.Store
            ):
                yield place or node, node


def _line(form: OldForm) -> int:
    line = (form.finding.element or "").rpartition(":")[2]
    return int(line) if line.isdigit() else 0

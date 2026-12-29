"""Write a field statement of one module so that it reads the same names in another."""

from __future__ import annotations

import ast
import builtins
from collections.abc import Iterable, Iterator
from pathlib import Path

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ProjectClasses
from protean.upgrade_rewrite.field_names import (
    declared_name,
    quoted_expression,
    quoted_text,
)
from protean.upgrade_rewrite.field_types import TypeNames, class_binds
from protean.upgrade_rewrite.field_values import Binding
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.scope import FUNCTIONS, dotted, last_name
from protean.upgrade_rewrite.source import Edit, SourceFile

# The name that stands for ``field`` in a statement before the move. No source binds it.
FIELD = "_protean_written_field"
# The modules whose types ``TypeNames`` writes through an import of the module.
_STANDARD = {"datetime", "decimal", "uuid"}
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


class LeftUnchanged(Exception):
    """The reason to leave a site, as the text that follows ``Left unchanged:``."""


class NameMover:
    """Give each name of a statement the spelling that a new class of ``target`` can read.

    ``cls`` stands for the new class. Its statements bind the names of its fields.
    ``place`` is the line that the new class comes before.
    """

    def __init__(
        self,
        classes: ProjectClasses,
        target: ModuleContext,
        cls: ast.ClassDef,
        place: int,
        field_name: str | None,
    ) -> None:
        self.classes = classes
        self.target = target
        self.cls = cls
        self.place = place
        # The spelling of ``field`` in ``target``, or ``None`` when another binding takes it.
        self.field_name = field_name
        self.changes = ImportChanges()
        self.types = TypeNames(target, cls, self.changes, self._bound_before)
        self.uses_field = False
        # What each name that the new class imports stands for.
        self._imported: dict[str, str] = {}

    def move(
        self, text: str, origin: ModuleContext, at: ast.stmt, added: ImportChanges
    ) -> str:
        """Return ``text`` for ``target``, and collect the imports it needs in ``changes``.

        ``origin`` holds ``at``, the statement that ``text`` comes from. ``added``
        holds the imports that ``text`` needs in ``origin``.

        Raises:
            LeftUnchanged: A name of ``text`` has no spelling that the new class can read.
        """
        return _Move(self, origin, at, added).text(text)

    # --- spellings in the target module ------------------------------------

    def field(self) -> str:
        """Return the local name of ``field``."""
        if self.field_name is None or class_binds(self.cls, self.field_name):
            raise LeftUnchanged(
                "another binding takes the name `field`, which the written class calls. Rename that binding, then run the command again."
            )
        self.require_before(self.field_name)
        self.uses_field = True
        return self.field_name

    def outside(self, path: str, parts: list[str], origin: ModuleContext) -> str:
        """Return the spelling of ``parts`` whose first name stands for the outside ``path``."""
        full = [*path.split("."), *parts[1:]]
        if full[0] == "builtins" and len(full) > 1:
            self.require_builtin(full[1])
            return ".".join(full[1:])
        if full[:2] == ["typing", "Any"]:
            return ".".join([self.types.any(), *full[2:]])
        if full[0] in _STANDARD and len(full) > 1:
            return ".".join([self.types.standard(full[0], full[1]), *full[2:]])
        module, _, name = path.rpartition(".")
        if module:
            local = self._outside_import(module, name)
        else:
            local = self._plain_import(path, full, origin)
        return ".".join([local, *parts[1:]])

    def require_builtin(self, name: str) -> None:
        """Raise when the new class cannot read the builtin ``name``."""
        if not self._free(name):
            raise LeftUnchanged(
                f"the module or the written class rebinds `{name}`, which a copied field needs as the builtin. Rename that binding, then run the command again."
            )

    def _outside_import(self, module: str, name: str) -> str:
        for local, (path, level, imported) in self.target.scope.imported.items():
            if not level and (path, imported) == (module, name) and self._usable(local):
                return local
        self._claim(name, f"{module}.{name}")
        self.changes.require(module, name)
        return name

    def _plain_import(self, path: str, full: list[str], origin: ModuleContext) -> str:
        """Return the name of an imported module, with each submodule that ``full`` reads."""
        submodules = {
            alias.name
            for node in ast.walk(origin.source.tree)
            if isinstance(node, ast.Import)
            for alias in node.names
            if alias.asname is None
            and "." in alias.name
            and full[: alias.name.count(".") + 1] == alias.name.split(".")
        }
        for local, module in self.target.scope.modules.items():
            if module == path and self._usable(local) and not submodules:
                return local
        bound = self.target.scope.modules.get(path) == path
        if bound:
            self.require_bound(path)
        if not bound or not self._usable(path):
            self._claim(path, path)
        self.changes.plain.update(submodules or {path})
        return path

    def project_name(self, binding: Binding, name: str, *, quoted: bool) -> str:
        """Return the local name of ``name``, which the project module of ``binding`` declares."""
        assert binding.module is not None
        if binding.module.source is self.target.source:
            self.require_bound(name, quoted=quoted)
            return name
        for local in self.target.scope.imported:
            found = self.classes.fields.bindings(
                self.target, ast.Name(local), self.target.source.tree
            )
            if [each.node for each in found] == [binding.node] and self._usable(local):
                return local
        file = binding.module.source.path
        module = self._module_path(file)
        self._claim(name, f"{file}:{name}")
        self.changes.require(module, name)
        self.changes.project.add(module)
        return name

    def require_bound(self, name: str, *, quoted: bool = False) -> None:
        """Raise when the new class cannot read the module's own ``name`` at its place."""
        if class_binds(self.cls, name):
            raise LeftUnchanged(
                f"the written class has a field called `{name}`, which hides the `{name}` that a copied field needs. Write the class by hand."
            )
        if not quoted:
            self.require_before(name)

    def require_before(self, name: str) -> None:
        """Raise when the module binds ``name`` after the place of the new class."""
        if not self._bound_before(name):
            raise LeftUnchanged(
                f"the module binds `{name}` after the place of the written class, which needs it. Move `{name}` up, then run the command again."
            )

    def _bound_before(self, name: str) -> bool:
        tree = self.target.source.tree
        statements = self.classes.binding_statements(self.target, name, tree)
        return all(statement.lineno < self.place for statement in statements)

    def _usable(self, local: str) -> bool:
        """Return whether the new class can read the imported name ``local``."""
        scope = self.target.scope
        return (
            local not in scope.module_names
            and local not in scope.conditional_imports
            and not class_binds(self.cls, local)
            and self._bound_before(local)
        )

    def _free(self, name: str) -> bool:
        scope = self.target.scope
        return (
            name not in scope.imported
            and name not in scope.modules
            and name not in scope.module_names
            and not class_binds(self.cls, name)
        )

    def _claim(self, name: str, meaning: str) -> None:
        """Take ``name`` for ``meaning`` in the target module."""
        if hasattr(builtins, name):
            raise LeftUnchanged(
                f"a copied field needs `{name}` from another module, and that import would hide Python's `{name}` in this one. Rename it, then run the command again."
            )
        if not self._free(name) or self._imported.setdefault(name, meaning) != meaning:
            raise LeftUnchanged(
                f"a copied field needs `{name}`, and this module or the written class binds `{name}` to something else. Rename that binding, then run the command again."
            )

    # --- the import path of a project module --------------------------------

    def _module_path(self, file: Path) -> str:
        """Return the path that the target module imports the project ``file`` by."""
        project, source = self.classes.project, self.target.source
        relative = False
        for statement in source.tree.body:
            if not isinstance(statement, ast.ImportFrom):
                continue
            found = project.resolve_import(
                source.path, statement.module, statement.level
            )
            if found == project.resolved(file):
                if statement.lineno >= self.place:
                    raise LeftUnchanged(
                        f"a copied field needs a name from `{file.name}`, and this module imports that file after the place of the written class. Move the import up, then run the command again."
                    )
                return "." * statement.level + (statement.module or "")
            relative = relative or (bool(statement.level) and found is not None)
        if self._imports_back(project.resolved(file)):
            raise LeftUnchanged(
                f"a copied field needs a name from `{file.name}`, and that module imports this one. The new import would make a cycle. Move the name to a module of its own, then run the command again."
            )
        path = self._relative_path(file) if relative else self._absolute_path(file)
        if path is None:
            raise LeftUnchanged(
                f"a copied field needs a name from `{file.name}`, and the command cannot tell how this module imports it. Import the name by hand, then run the command again."
            )
        return path

    def _absolute_path(self, file: Path) -> str | None:
        project = self.classes.project
        file, top = project.resolved(file), project.resolved(project.root)
        for root in (top / "src", top):
            if file.is_relative_to(root):
                parts = _module_parts(file.relative_to(root))
                path = ".".join(parts)
                found = project.resolve_import(self.target.source.path, path, 0)
                valid = parts and all(part.isidentifier() for part in parts)
                return path if valid and found == file else None
        return None

    def _relative_path(self, file: Path) -> str | None:
        project = self.classes.project
        file = project.resolved(file)
        folder = project.resolved(self.target.source.path).parent
        level = 1
        while not file.is_relative_to(folder):
            folder = folder.parent
            level += 1
        parts = _module_parts(file.relative_to(folder))
        if not all(part.isidentifier() for part in parts):
            return None
        return "." * level + ".".join(parts)

    def _imports_back(self, file: Path) -> bool:
        """Return whether the imports that run when ``file`` loads lead to the target module."""
        target = self.classes.project.resolved(self.target.source.path)
        waiting, seen = [file], {file}
        while waiting:
            for each in self._imported_files(waiting.pop()):
                if each == target:
                    return True
                if each not in seen:
                    seen.add(each)
                    waiting.append(each)
        return False

    def _imported_files(self, file: Path) -> set[Path]:
        """Return each project file that an import names, for the imports that run when ``file`` loads."""
        project = self.classes.project
        source = project.parse(file).source
        named: list[tuple[str | None, int]] = []
        for statement in _load_imports(source.tree.body if source is not None else []):
            if isinstance(statement, ast.Import):
                named.extend((alias.name, 0) for alias in statement.names)
            else:
                path = statement.module
                named.append((path, statement.level))
                # ``from package import module`` loads the module too.
                named.extend(
                    (f"{path}.{alias.name}" if path else alias.name, statement.level)
                    for alias in statement.names
                )
        found = (project.resolve_import(file, path, level) for path, level in named)
        return {each for each in found if each is not None}


def _load_imports(nodes: Iterable[ast.AST]) -> Iterator[ast.Import | ast.ImportFrom]:
    """Yield each import under ``nodes``, except in a function or an ``if TYPE_CHECKING`` body."""
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.If) and last_name(node.test) == "TYPE_CHECKING":
            yield from _load_imports(node.orelse)
        elif isinstance(
            node, (ast.stmt, ast.ExceptHandler, ast.match_case)
        ) and not isinstance(node, FUNCTIONS):
            yield from _load_imports(ast.iter_child_nodes(node))


class _Move:
    """The move of one statement."""

    def __init__(
        self,
        mover: NameMover,
        origin: ModuleContext,
        at: ast.stmt,
        added: ImportChanges,
    ) -> None:
        self.mover = mover
        self.origin = origin
        self.at = at
        # The outside path of each name that ``added`` binds.
        self.added = {module.split(".")[0]: module for module in added.plain}
        for module, aliases in added.add.items():
            for name, asname in aliases:
                self.added[asname or name] = f"{module}.{name}"

    def text(self, text: str, *, quoted: bool = False) -> str:
        """Return ``text`` with each name in its new spelling."""
        source = SourceFile(self.origin.source.path, text, ast.parse(text))
        edits = []
        for node in _names(source):
            new = self._spelling(dotted(node), quoted=quoted)
            edits.append(Edit(source.start(node), source.end(node), new))
        for constant in _quoted_types(source.tree):
            inner = self.text(str(constant.value), quoted=True)
            start, end = source.start(constant), source.end(constant)
            edits.append(Edit(start, end, quoted_text(inner)))
        return source.apply(edits)

    def _spelling(self, parts: list[str], *, quoted: bool) -> str:
        root = parts[0]
        if root == FIELD:
            return self.mover.field()
        if root in self.added:
            return self.mover.outside(self.added[root], parts, self.origin)
        binding = self._binding(ast.Name(root), parts, quoted=quoted)
        used = 1
        # A module of the project: follow the path to the name it declares.
        while isinstance(binding.node, ast.Module) and used < len(parts):
            used += 1
            path = quoted_expression(".".join(parts[:used]))
            assert path is not None
            binding = self._binding(path, parts, quoted=quoted)
        if binding.external:
            return self.mover.outside(
                binding.external, [root, *parts[used:]], self.origin
            )
        name = self._declared(binding, ".".join(parts))
        if self.origin.source is self.mover.target.source:
            self.mover.require_bound(root, quoted=quoted)
            return ".".join(parts)
        local = self.mover.project_name(binding, name, quoted=quoted)
        return ".".join([local, *parts[used:]])

    def _binding(self, path: ast.expr, parts: list[str], *, quoted: bool) -> Binding:
        """Return the only thing that ``path`` stands for in the module of the field."""
        found = self.mover.classes.fields.bindings(self.origin, path, self.at)
        if not found and quoted:
            text = ast.Constant(".".join(parts))
            ref = self.mover.classes.resolve(self.origin, text, self.at)
            if ref is not None:
                return Binding(ref.module, ref.cls)
        if len(found) != 1:
            raise LeftUnchanged(
                f"the source does not show one meaning for `{'.'.join(parts)}`. Write the class by hand."
            )
        return found[0]

    @staticmethod
    def _declared(binding: Binding, text: str) -> str:
        """Return the name that ``binding`` has at the top level of its module."""
        node = binding.node
        if binding.module is None or node not in binding.module.source.tree.body:
            raise LeftUnchanged(
                f"`{text}` is not declared at module level, so the written class cannot read it. Declare it at module level, then run the command again."
            )
        name = None
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
        elif isinstance(node, ast.TypeAlias):
            name = node.name.id
        elif isinstance(node, ast.stmt):
            name = declared_name(node)
        if name is None:
            raise LeftUnchanged(
                f"the command cannot read the statement that binds `{text}`. Give `{text}` a statement of its own, then run the command again."
            )
        return name


def _module_parts(path: Path) -> list[str]:
    parts = list(path.with_suffix("").parts)
    return parts[:-1] if parts[-1:] == ["__init__"] else parts


def _names(source: SourceFile) -> list[ast.expr]:
    """Return each name that a statement reads from the scope around it.

    Each one is the longest dotted path that starts with the name.
    """
    found = []
    for node in _outer_names(source.tree, frozenset()):
        path: ast.expr = node
        parent = source.parents.get(path)
        while isinstance(parent, ast.Attribute):
            path = parent
            parent = source.parents.get(path)
        found.append(path)
    return found


def _outer_names(node: ast.AST, bound: frozenset[str]) -> Iterator[ast.Name]:
    """Yield each name read under ``node`` that no lambda or comprehension around it binds.

    ``bound`` holds the names that the scopes around ``node`` bind.
    """
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load) and node.id not in bound:
            yield node
        return
    outside: list[ast.AST] = []
    inside = list(ast.iter_child_nodes(node))
    own: set[str] = set()
    if isinstance(node, ast.Lambda):
        # The defaults of a lambda run in the scope around it.
        outside, inside = [node.args], [node.body]
        own = {a.arg for a in ast.iter_child_nodes(node.args) if isinstance(a, ast.arg)}
        own |= _stored(each.target for each in _walruses(node.body))
    elif isinstance(node, _COMPREHENSIONS):
        # The first iterable of a comprehension runs in the scope around it.
        first = node.generators[0].iter
        outside = [first]
        inside = [
            child
            for part in (node, *node.generators)
            for child in ast.iter_child_nodes(part)
            if child is not first and not isinstance(child, ast.comprehension)
        ]
        own = _stored(each.target for each in node.generators)
    for child in outside:
        yield from _outer_names(child, bound)
    for child in inside:
        yield from _outer_names(child, bound | own)


def _walruses(node: ast.AST) -> Iterator[ast.NamedExpr]:
    """Yield each ``:=`` under ``node`` that binds its name in the scope of ``node``."""
    if isinstance(node, ast.NamedExpr):
        yield node
    # Only the defaults of a nested lambda run in this scope.
    inside = [node.args] if isinstance(node, ast.Lambda) else ast.iter_child_nodes(node)
    for child in inside:
        yield from _walruses(child)


def _stored(targets: Iterable[ast.expr]) -> set[str]:
    """Return the names that ``targets`` bind."""
    return {
        node.id
        for target in targets
        for node in ast.walk(target)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }


def _quoted_types(tree: ast.Module) -> list[ast.Constant]:
    """Return each quoted type in the annotation of the statement, or in a type that was quoted itself."""
    found: list[ast.Constant] = []
    waiting: list[ast.AST] = [
        statement.annotation if isinstance(statement, ast.AnnAssign) else statement
        for statement in tree.body
    ]
    while waiting:
        node = waiting.pop()
        # The strings of ``Literal`` and of a call are values.
        literal = isinstance(node, ast.Subscript) and dotted(node.value)[-1:] == [
            "Literal"
        ]
        if literal or isinstance(node, ast.Call):
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if quoted_expression(node.value) is not None:
                found.append(node)
            continue
        waiting.extend(ast.iter_child_nodes(node))
    return found

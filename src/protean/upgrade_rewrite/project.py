"""Find a project's files, its domain files and each domain's folder from the source.

The rules follow ADR-0051 decision 3. Nothing here imports the code it reads.
"""

from __future__ import annotations

import ast
import os
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from protean.upgrade_rewrite.source import SourceFile, read_source
from protean.utils import folders

if TYPE_CHECKING:
    from protean.upgrade_rewrite.associations import Links
    from protean.upgrade_rewrite.config_writes import ConfigWrite
    from protean.upgrade_rewrite.database_models import Moves
    from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog
    from protean.upgrade_rewrite.forms import Form
    from protean.upgrade_rewrite.scope import Scope


type Function = ast.FunctionDef | ast.AsyncFunctionDef
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class FolderStatus(Enum):
    """What the source settles about the folder of a domain."""

    # The domain's folder is the folder of its domain file.
    OWN = "own"
    # A module calls ``init(traverse=False)`` on the domain, so the domain has no folder.
    NONE = "none"
    # Another domain file in the same folder claims it too.
    SHARED = "shared"
    # ``root_path`` names a folder the source cannot settle.
    UNSETTLED = "unsettled"


@dataclass
class DomainInfo:
    """A module-level ``name = Domain(...)`` assignment in a domain file."""

    file: Path
    name: str
    status: FolderStatus
    # The ``Domain(...)`` call.
    call: ast.Call

    @property
    def folder(self) -> Path:
        """Return the folder that holds the domain file."""
        return self.file.parent


@dataclass
class ParseResult:
    """The parsed file, or the error that stopped the parse."""

    source: SourceFile | None
    error: SyntaxError | OSError | None = None


@dataclass
class Project:
    """The files the command reads, and the domains it finds in the project."""

    root: Path
    targets: list[Path]
    domains: list[DomainInfo] = field(default_factory=list)
    # The folders under the target that the walk cannot read.
    unreadable: list[tuple[Path, OSError]] = field(default_factory=list)
    # The folders of the whole project that the walk cannot read.
    unlisted: list[tuple[Path, OSError]] = field(default_factory=list)
    # Each file of the project that parses.
    sources: list[SourceFile] = field(default_factory=list)
    # The calls on a class of another module, by the file and name of that class.
    # ``None`` until ``elements`` collects them.
    calls_elsewhere: dict[tuple[Path, str], list[Form]] | None = None
    # The parent and child pairs of the project. ``None`` until ``associations`` reads them.
    links: Links | None = None
    # The fields that each element class declares. ``None`` until ``report_rules`` reads them.
    catalog: FieldCatalog | None = None
    # The fields that no event sets, by file. ``None`` until ``report_rules`` reads them.
    unapplied: dict[Path, list[CatalogField]] | None = None
    # The database models the stored names move to. ``None`` until ``database_models`` plans them.
    moves: Moves | None = None
    # The statements that change the config of a domain. ``None`` until ``config_writes`` reads them.
    config_writes: list[ConfigWrite] | None = None
    # The files whose rewritten text failed the compile check, so no model may move there.
    blocked: set[Path] = field(default_factory=set)
    # The one ``Scope`` of each module. Only ``Scope.of`` writes it.
    scopes: dict[SourceFile, Scope] = field(default_factory=dict)
    _parsed: dict[Path, ParseResult] = field(default_factory=dict)
    _unparsed: dict[Path, str | None] | None = None
    _configs: dict[Path, dict[str, Any] | None] = field(default_factory=dict)
    # The source does not change while a scan runs, so each answer below is kept
    # for the length of the scan.
    _resolved: dict[Path, Path] = field(default_factory=dict)
    _imports: dict[tuple[Path | None, str | None, int], Path | None] = field(
        default_factory=dict
    )
    # Whether each folder ends the walk up from a file to its domain.
    _outermost: dict[Path, bool] = field(default_factory=dict)
    # The domains by file and name. ``None`` until first read.
    _by_name: dict[tuple[Path, str], DomainInfo] | None = None
    # The domains that own a folder, by folder. ``settle_domains`` builds it once
    # each status is final.
    _owners: dict[Path, list[DomainInfo]] | None = None

    def resolved(self, path: Path) -> Path:
        """Return ``path`` made absolute with its symlinks resolved."""
        if path not in self._resolved:
            self._resolved[path] = path.resolve()
        return self._resolved[path]

    def parse(self, path: Path) -> ParseResult:
        """Return the parsed file at ``path``, parsing it once."""
        path = self.resolved(path)
        if path not in self._parsed:
            try:
                self._parsed[path] = ParseResult(read_source(path))
            except (SyntaxError, OSError) as exc:
                self._parsed[path] = ParseResult(None, exc)
        return self._parsed[path]

    def unparsed(self) -> dict[Path, str | None]:
        """Return the text of each file that Python cannot parse, or ``None`` for a file or folder that does not read."""
        if self._unparsed is None:
            failed = [path for path, each in self._parsed.items() if each.error]
            self._unparsed = {path: _text(path) for path in failed}
            folders_left = [*self.unreadable, *self.unlisted]
            self._unparsed.update((folder, None) for folder, _ in folders_left)
        return self._unparsed

    def config(self, path: Path) -> dict[str, Any] | None:
        """Return the TOML tables of ``path``, reading it once.

        ``None`` means the file cannot be read or is not valid TOML.
        """
        if path not in self._configs:
            try:
                self._configs[path] = tomllib.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._configs[path] = None
        return self._configs[path]

    def domain(self, file: Path, name: str) -> DomainInfo | None:
        """Return the domain that module-level ``name`` binds in ``file``."""
        if self._by_name is None:
            self._by_name = {}
            for info in self.domains:
                self._by_name.setdefault((info.file, info.name), info)
        return self._by_name.get((self.resolved(file), name))

    def folder_domains(self, file: Path) -> list[DomainInfo]:
        """Return the domains of the deepest folder that holds ``file``.

        More than one domain in the list means domain files share the folder.
        """
        owners = self._settled_owners()
        for folder in self._folders_around(self.resolved(file).parent):
            if folder in owners:
                return list(owners[folder])
        return []

    def _folders_around(self, directory: Path) -> list[Path]:
        """Return ``directory`` and each folder above it whose domain would hold it, deepest first.

        A skipped folder or a folder with a config file puts the folders above it
        outside, as ``domain.init()`` does. The list also stops at the project root.
        """
        around: list[Path] = []
        for folder in (directory, *directory.parents):
            around.append(folder)
            if self._is_outermost(folder):
                break
        return around

    def _is_outermost(self, folder: Path) -> bool:
        if folder not in self._outermost:
            self._outermost[folder] = (
                folder == self.root or _skipped(folder) or folders.holds_config(folder)
            )
        return self._outermost[folder]

    def resolve_import(
        self, module_file: Path, module: str | None, level: int
    ) -> Path | None:
        """Return the file that an import of ``module`` from ``module_file`` names.

        An absolute import resolves to ``<root>/a/b.py``, ``<root>/a/b/__init__.py``
        or the same paths under ``<root>/src``. A relative import resolves
        through the folder of ``module_file``.
        """
        base = self.resolved(module_file).parent if level else None
        key = (base, module, level)
        if key not in self._imports:
            self._imports[key] = self._find_import(base, module, level)
        return self._imports[key]

    def _find_import(
        self, base: Path | None, module: str | None, level: int
    ) -> Path | None:
        parts = module.split(".") if module else []
        if base is not None:
            for _ in range(level - 1):
                base = base.parent
            candidates = [base.joinpath(*parts)]
        else:
            candidates = [self.root.joinpath(*parts), self.root.joinpath("src", *parts)]
        for candidate in candidates:
            paths = [candidate / "__init__.py"]
            if parts:
                paths.insert(0, candidate.with_name(candidate.name + ".py"))
            for path in paths:
                if path.is_file():
                    return path.resolve()
        return None

    def find_domain(
        self, file: Path, name: str, seen: frozenset[tuple[Path, str]] = frozenset()
    ) -> DomainInfo | None:
        """Return the domain that ``name`` binds in ``file``, through its re-exports.

        A module-level ``from x import name`` in ``file`` leads to the module ``x``.
        """
        found = self.domain(file, name)
        key = (self.resolved(file), name)
        if found is not None or key in seen:
            return found
        origin = self._imported_from(file, name)
        if origin is None:
            return None
        return self.find_domain(*origin, seen | {key})

    def find_function(
        self, file: Path, name: str, seen: frozenset[tuple[Path, str]] = frozenset()
    ) -> Function | None:
        """Return the function that a top-level ``def`` binds to ``name`` in ``file``, through its re-exports."""
        source = self.parse(file).source
        key = (self.resolved(file), name)
        if source is None or key in seen:
            return None
        for statement in source.tree.body:
            if isinstance(statement, _FUNCTIONS) and statement.name == name:
                return statement
        origin = self._imported_from(file, name)
        return self.find_function(*origin, seen | {key}) if origin else None

    def unowned_domains(self, file: Path) -> list[DomainInfo]:
        """Return the domains that own no folder and whose domain file sits at or above ``file``.

        A skipped folder or a folder with a config file between the two leaves the
        domain out.
        """
        owners = self._settled_owners()
        around = self._folders_around(self.resolved(file).parent)
        return [
            info
            for info in self.domains
            if info.folder in around and info not in owners.get(info.folder, [])
        ]

    def settle_domains(self) -> None:
        """Mark the domains whose files share a folder, and index the domains by folder.

        Call it after the status of each domain is final. ``folder_domains`` and
        ``unowned_domains`` raise ``RuntimeError`` before it runs.
        """
        self._owners = defaultdict(list)
        for info in self.domains:
            if info.status in (FolderStatus.OWN, FolderStatus.SHARED):
                self._owners[info.folder].append(info)
        for infos in self._owners.values():
            if len(infos) > 1:
                for info in infos:
                    info.status = FolderStatus.SHARED

    def _settled_owners(self) -> dict[Path, list[DomainInfo]]:
        if self._owners is None:
            raise RuntimeError("The domains are not settled. Call settle_domains().")
        return self._owners

    def class_file(self, file: Path, name: str) -> Path | None:
        """Return the file that declares the class ``name`` of ``file``, as ``class_origin`` finds it."""
        origin = self.class_origin(file, name)
        return origin[0] if origin is not None else None

    def class_origin(
        self, file: Path, name: str, seen: frozenset[tuple[Path, str]] = frozenset()
    ) -> tuple[Path, str] | None:
        """Return the file and the name of the module-level class statement that ``name`` stands for in ``file``.

        The lookup follows re-exports, and an alias leads to the name in the class
        statement. ``None`` means the command cannot find that class statement.
        """
        key = (self.resolved(file), name)
        source = self.parse(file).source
        if source is None or key in seen:
            return None
        if any(
            isinstance(s, ast.ClassDef) and s.name == name for s in source.tree.body
        ):
            return key
        origin = self._imported_from(file, name)
        if origin is None:
            return None
        return self.class_origin(*origin, seen | {key})

    def _imported_from(self, file: Path, name: str) -> tuple[Path, str] | None:
        """Return the module and the name that a module-level ``from`` import binds to ``name``."""
        source = self.parse(file).source
        if source is None:
            return None
        for statement in source.tree.body:
            if not isinstance(statement, ast.ImportFrom):
                continue
            for alias in statement.names:
                if (alias.asname or alias.name) != name:
                    continue
                target = self.resolve_import(file, statement.module, statement.level)
                if target is not None:
                    return target, alias.name
        return None


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _skipped(path: Path) -> bool:
    try:
        return path.name == "site-packages" or folders.is_skipped(path)
    except OSError:
        # Before Python 3.14, ``is_file()`` raises in a folder it cannot search.
        # The walk then lists the folder as unreadable.
        return False


def project_root(target: Path) -> Path:
    """Return the nearest folder at or above ``target`` that holds ``pyproject.toml``.

    With none, the folder of ``target`` is the root.
    """
    start = target if target.is_dir() else target.parent
    start = start.resolve()
    for directory in (start, *start.parents):
        if (directory / "pyproject.toml").is_file():
            return directory
    return start


def python_files(
    target: Path, unreadable: list[tuple[Path, OSError]] | None = None
) -> list[Path]:
    """Return the ``.py`` files under ``target`` that the command reads, sorted.

    The walk skips ``site-packages`` and every folder that ``domain.init()``
    skips, as ``folders.is_skipped`` defines them. A symlinked file is skipped too.
    Each folder the walk cannot read goes into ``unreadable`` when it is given.
    """
    if target.is_file():
        return [target] if target.suffix == ".py" else []

    def failed(exc: OSError) -> None:
        if unreadable is not None:
            unreadable.append((Path(exc.filename), exc))

    found: list[Path] = []
    for directory, subdirectories, files in os.walk(target, onerror=failed):
        here = Path(directory)
        subdirectories[:] = sorted(
            name for name in subdirectories if not _skipped(here / name)
        )
        found.extend(
            here / name
            for name in sorted(files)
            if name.endswith(".py") and not (here / name).is_symlink()
        )
    return found


def read_project(target: Path) -> Project:
    """Read the project around ``target`` and find its domain files.

    Each domain gets the status its own file settles. A call of
    ``init(traverse=False)`` in another module, and a folder that holds more
    than one domain, are for the caller to settle.
    """
    target = target.resolve()
    root = project_root(target)
    unreadable: list[tuple[Path, OSError]] = []
    project = Project(root=root, targets=python_files(target, unreadable))
    project.unreadable = unreadable
    for path in python_files(root, project.unlisted):
        source = project.parse(path).source
        if source is not None:
            project.sources.append(source)
            project.domains.extend(_domains_in(source))
    return project


def _domains_in(source: SourceFile) -> list[DomainInfo]:
    found = []
    for name, call in module_domains(source.tree).items():
        if _root_path_unsettled(call):
            status = FolderStatus.UNSETTLED
        else:
            status = FolderStatus.OWN
        found.append(DomainInfo(source.path.resolve(), name, status, call))
    return found


_DOMAIN_MODULES = ("protean", "protean.domain")


def module_domains(tree: ast.Module) -> dict[str, ast.Call]:
    """Return each module-level name bound to a call of Protean's ``Domain``, with the call."""
    found: dict[str, ast.Call] = {}
    aliases = _domain_aliases(tree)
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets = [statement.target]
        else:
            continue
        value = statement.value
        if not (
            isinstance(value, ast.Call) and _is_domain_constructor(value.func, aliases)
        ):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                found[target.id] = value
    return found


def _domain_aliases(tree: ast.Module) -> set[str]:
    """Return the names and dotted names that module-level imports bind to Protean's ``Domain``."""
    names: set[str] = set()
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0:
            names.update(_from_aliases(statement))
        elif isinstance(statement, ast.Import):
            names.update(_import_aliases(statement))
    return names


def _from_aliases(statement: ast.ImportFrom) -> set[str]:
    names = set()
    for alias in statement.names:
        local = alias.asname or alias.name
        if alias.name == "Domain" and statement.module in _DOMAIN_MODULES:
            names.add(local)
        elif alias.name == "domain" and statement.module == "protean":
            names.add(f"{local}.Domain")
    return names


def _import_aliases(statement: ast.Import) -> set[str]:
    names = set()
    for alias in statement.names:
        if alias.name not in _DOMAIN_MODULES:
            continue
        if alias.asname:
            names.add(f"{alias.asname}.Domain")
        else:
            names.update(f"{module}.Domain" for module in _DOMAIN_MODULES)
    return names


def _is_domain_constructor(func: ast.expr, aliases: set[str]) -> bool:
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if not isinstance(func, ast.Name):
        return False
    return ".".join([func.id, *reversed(parts)]) in aliases


def _root_path_unsettled(call: ast.Call) -> bool:
    """Return whether ``root_path`` is given as anything but ``None`` or ``__file__``."""
    value: ast.expr | None = call.args[0] if call.args else None
    for keyword in call.keywords:
        if keyword.arg == "root_path":
            value = keyword.value
        elif keyword.arg is None:
            return True
    if value is None or isinstance(value, ast.Starred):
        return isinstance(value, ast.Starred)
    if isinstance(value, ast.Constant) and value.value is None:
        return False
    return not (isinstance(value, ast.Name) and value.id == "__file__")


def is_init_without_traverse(node: ast.AST) -> bool:
    """Return whether ``node`` is a call ``<receiver>.init(traverse=False)``."""
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "init"
    ):
        return False
    values = [k.value for k in node.keywords if k.arg == "traverse"]
    values.extend(node.args[:1])
    return any(isinstance(v, ast.Constant) and v.value is False for v in values)

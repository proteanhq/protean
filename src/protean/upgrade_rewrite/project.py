"""Find a project's files, its domain files and each domain's folder from the source.

The rules follow ADR-0051 decision 3. Nothing here imports the code it reads.
"""

from __future__ import annotations

import ast
import os
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from protean.upgrade_rewrite.source import SourceFile, read_source
from protean.utils import folders


class FolderStatus(Enum):
    """What the source settles about the folder of a domain."""

    # The domain's folder is the folder of its domain file.
    OWN = "own"
    # The domain file calls ``init(traverse=False)``, so the domain has no folder.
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

    @property
    def folder(self) -> Path:
        return self.file.parent


@dataclass
class ParseResult:
    source: SourceFile | None
    error: SyntaxError | None = None


@dataclass
class Project:
    """The files the command reads, and the domains it finds in the project."""

    root: Path
    targets: list[Path]
    domains: list[DomainInfo] = field(default_factory=list)
    _parsed: dict[Path, ParseResult] = field(default_factory=dict)

    def parse(self, path: Path) -> ParseResult:
        """Return the parsed file at ``path``, parsing it once."""
        path = path.resolve()
        if path not in self._parsed:
            try:
                self._parsed[path] = ParseResult(read_source(path))
            except SyntaxError as exc:
                self._parsed[path] = ParseResult(None, exc)
            except OSError as exc:
                self._parsed[path] = ParseResult(None, SyntaxError(str(exc)))
        return self._parsed[path]

    def domain(self, file: Path, name: str) -> DomainInfo | None:
        """Return the domain that module-level ``name`` binds in ``file``."""
        file = file.resolve()
        return next(
            (d for d in self.domains if d.file == file and d.name == name), None
        )

    def folder_domains(self, file: Path) -> list[DomainInfo]:
        """Return the domains whose folder holds ``file``, nearest folder first.

        Two domains in the list mean two domain files share the folder.
        """
        directory = file.resolve().parent
        best: list[DomainInfo] = []
        best_depth = -1
        for info in self.domains:
            if info.status not in (FolderStatus.OWN, FolderStatus.SHARED):
                continue
            if not _contains(info.folder, directory):
                continue
            depth = len(info.folder.parts)
            if depth > best_depth:
                best, best_depth = [info], depth
            elif depth == best_depth:
                best.append(info)
        return best

    def resolve_import(
        self, module_file: Path, module: str | None, level: int
    ) -> Path | None:
        """Return the file that an import of ``module`` from ``module_file`` names.

        An absolute import resolves to ``<root>/a/b.py`` or
        ``<root>/src/a/b.py``. A relative import resolves through the folder of
        ``module_file``.
        """
        parts = module.split(".") if module else []
        if level:
            base = module_file.resolve().parent
            for _ in range(level - 1):
                base = base.parent
            candidates = [base.joinpath(*parts)] if parts else []
        else:
            candidates = [self.root.joinpath(*parts), self.root.joinpath("src", *parts)]
        for candidate in candidates:
            path = candidate.with_name(candidate.name + ".py")
            if path.is_file():
                return path.resolve()
        return None


def _contains(root: Path, directory: Path) -> bool:
    """Return whether the folder of a domain rooted at ``root`` holds ``directory``.

    A skipped folder or a folder with a config file between them puts
    ``directory`` outside, as ``domain.init()`` does.
    """
    try:
        parts = directory.relative_to(root).parts
    except ValueError:
        return False
    current = root
    for part in parts:
        current = current / part
        if _skipped(current) or folders.holds_config(current):
            return False
    return True


def _skipped(path: Path) -> bool:
    return path.name == "site-packages" or folders.is_skipped(path)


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


def python_files(target: Path) -> list[Path]:
    """Return the ``.py`` files under ``target`` that the command reads, sorted.

    The walk skips ``site-packages`` and every folder that ``domain.init()``
    skips: ``__pycache__``, a dot folder, a folder that holds ``pyvenv.cfg``
    and a symlinked folder. A symlinked file is skipped too.
    """
    if target.is_file():
        return [target] if target.suffix == ".py" else []
    found: list[Path] = []
    for directory, subdirectories, files in os.walk(target):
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


def load_project(target: Path) -> Project:
    """Read the project around ``target`` and find its domain files."""
    root = project_root(target)
    project = Project(root=root, targets=python_files(target))
    found: list[DomainInfo] = []
    for path in python_files(root):
        parsed = project.parse(path)
        if parsed.source is not None:
            found.extend(_domains_in(parsed.source))
    _mark_shared(found)
    project.domains = found
    return project


def _domains_in(source: SourceFile) -> list[DomainInfo]:
    found = []
    for name, call in module_domains(source.tree).items():
        if _root_path_unsettled(call):
            status = FolderStatus.UNSETTLED
        elif _calls_init_without_traverse(source.tree, name):
            status = FolderStatus.NONE
        else:
            status = FolderStatus.OWN
        found.append(DomainInfo(source.path.resolve(), name, status))
    return found


def _mark_shared(found: list[DomainInfo]) -> None:
    by_folder: dict[Path, list[DomainInfo]] = defaultdict(list)
    for info in found:
        if info.status is FolderStatus.OWN:
            by_folder[info.folder].append(info)
    for infos in by_folder.values():
        if len(infos) > 1:
            for info in infos:
                info.status = FolderStatus.SHARED


def module_domains(tree: ast.Module) -> dict[str, ast.Call]:
    """Return each module-level name bound to a ``Domain(...)`` call, with the call."""
    found: dict[str, ast.Call] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets = [statement.target]
        else:
            continue
        value = statement.value
        if not (isinstance(value, ast.Call) and _is_domain_constructor(value.func)):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                found[target.id] = value
    return found


def _is_domain_constructor(func: ast.expr) -> bool:
    if isinstance(func, ast.Name):
        return func.id == "Domain"
    return isinstance(func, ast.Attribute) and func.attr == "Domain"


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


def _calls_init_without_traverse(tree: ast.Module, name: str) -> bool:
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "init"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
        ):
            continue
        values = [k.value for k in node.keywords if k.arg == "traverse"]
        values.extend(node.args[:1])
        if any(isinstance(v, ast.Constant) and v.value is False for v in values):
            return True
    return False

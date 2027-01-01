"""Find the modules that declare the parents of the entities in a module.

mypy reads one file at a time, and a child's file says nothing about its parent.
The plugin needs the parent's module first, to type the child's link.

A wrong parent costs mypy one extra module to read, and a missed parent loses a link.
So each function here keeps a class that it cannot rule out.
"""

import ast
import os
import re
import sys
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from mypy.find_sources import InvalidSourceList, SourceFinder
from mypy.fscache import FileSystemCache
from mypy.options import Options

from protean.ext._mypy_identity import project_folders

_CLASS_KEYWORD = re.compile(rb"\bclass\b")

# The packages whose classes are no aggregate or entity of a project.
_PLAIN_PACKAGES = sys.stdlib_module_names | {"pydantic", "pydantic_core"}
_PARENT_BASES = frozenset({"Aggregate", "Entity"})

# The forms of an annotation that can hold a child in their brackets.
_CONTAINERS = frozenset({"list", "List", "Optional", "Union", "Annotated"})

# A class, as its file and its name.
type _ClassName = tuple[Path, str]


@dataclass
class _Class:
    """A class statement, with each name as its module writes it."""

    bases: list[str] = field(default_factory=list)
    field_types: list[str] = field(default_factory=list)


@dataclass
class _Module:
    """The classes of a file, and what stands behind each other name."""

    classes: dict[str, _Class] = field(default_factory=dict)
    # The full name behind each imported name. One from a relative import starts with
    # the dots of that import.
    imports: dict[str, str] = field(default_factory=dict)
    # Each module that a ``*`` import reads, written like a full name.
    star_imports: list[str] = field(default_factory=list)
    # The names behind a name that an assignment or a ``type`` statement gives.
    aliases: dict[str, list[str]] = field(default_factory=dict)


class ParentModules:
    """Maps a module to the modules of the aggregates and entities that hold its entities."""

    def __init__(self, root: Path, options: Options) -> None:
        self._root = root
        self._finder = SourceFinder(FileSystemCache(), options)
        self._search_path = [
            os.path.abspath(folder)
            for folder in [
                *os.environ.get("MYPYPATH", "").split(os.pathsep),
                *options.mypy_path,
            ]
            if folder
        ]
        # The module name and the import folder that mypy gives each file by default.
        self._modules: dict[Path, tuple[str, str]] = {}
        self._files: dict[str, list[Path]] = {}
        self._parsed: dict[Path, _Module] = {}
        self._parents: dict[Path, set[Path]] | None = None

    def of(self, module: str, path: str) -> list[str]:
        """Return the parent modules of *module*, whose file is *path*."""
        if self._parents is None:
            self._parents = self._read_parents()
        file = Path(os.path.abspath(path))
        import_folder = _import_folder(file, module)
        if import_folder is None:
            return []
        # mypy reports a module that it cannot find, so each name returned here is one
        # that it finds from these folders.
        folders = [import_folder, *self._search_path]
        named_by_default = self._modules.get(file, ("", ""))[0] == module
        names = {
            self._default_name(parent, folders)
            if named_by_default
            else _name_below(parent, folders)
            for parent in self._parents.get(file, ())
        }
        return sorted(filter(None, names))

    def _default_name(self, file: Path, folders: list[str]) -> str | None:
        name, import_folder = self._modules[file]
        return name if import_folder in folders else None

    def _read_parents(self) -> dict[Path, set[Path]]:
        for folder, filenames in project_folders(self._root):
            for filename in filenames:
                if filename.endswith(".py"):
                    self._add_file(folder / filename)
        parents: dict[Path, set[Path]] = {}
        for file in self._modules:
            for child_file in self._files_of_children(file) - {file}:
                parents.setdefault(child_file, set()).add(file)
        return parents

    def _files_of_children(self, file: Path) -> set[Path]:
        """Return the files of the entities that the classes in *file* hold."""
        if not _CLASS_KEYWORD.search(_read(file)):
            return set()
        return {
            child_file
            for name in self._module(file).classes
            for child_file, _ in self._children((file, name))
        }

    def _add_file(self, file: Path) -> None:
        """Record *file* under each name that an import can give it."""
        try:
            name, import_folder = self._finder.crawl_up(str(file))
        except InvalidSourceList:
            return
        self._modules[file] = (name, import_folder)
        parts = _module_path(file).relative_to(self._root).parts
        shortest = len(name.split("."))
        longer = {".".join(parts[start:]) for start in range(len(parts) - shortest + 1)}
        for known_as in {name, *longer}:
            self._files.setdefault(known_as, []).append(file)

    def _children(self, parent: _ClassName) -> Iterator[_ClassName]:
        """Yield each entity that *parent* or one of its base classes holds."""
        ancestry = self._ancestry(parent)
        if not self._can_be_element(ancestry):
            return
        for file, name in ancestry:
            for written in self._module(file).classes[name].field_types:
                for child in self._resolve(file, written):
                    if isinstance(child, tuple) and self._can_be_element(
                        self._ancestry(child)
                    ):
                        yield child

    def _can_be_element(self, ancestry: list[_ClassName]) -> bool:
        """Tell whether a class with these project classes behind it can be an aggregate or an entity.

        A class from a package outside the project can be one, except a class of
        the standard library or Pydantic.
        """
        return any(
            _is_element_base(resolved)
            for file, name in ancestry
            for base in self._module(file).classes[name].bases
            for resolved in self._resolve(file, base)
            if isinstance(resolved, str)
        )

    def _ancestry(self, name: _ClassName) -> list[_ClassName]:
        """Return the class and each of its base classes that the project declares."""
        found = [name]
        for file, class_name in found:
            for base in self._module(file).classes[class_name].bases:
                for resolved in self._resolve(file, base):
                    if isinstance(resolved, tuple) and resolved not in found:
                        found.append(resolved)
        return found

    def _resolve(self, file: Path, written: str) -> list[_ClassName | str]:
        """Return each class that the name *written* in *file* can mean.

        A class outside the project comes back as its full name.
        """
        found: list[_ClassName | str] = []
        names = [(file, written)]
        followed: set[_ClassName] = set()
        for source, name in names:
            module = self._module(source)
            head = name.partition(".")[0]
            if name in module.classes:
                found.append((source, name))
            elif head in module.aliases:
                # ``node = node.next`` would otherwise never end.
                if (source, head) not in followed:
                    followed.add((source, head))
                    names += [
                        (source, meaning) for meaning in _alias_meanings(module, name)
                    ]
            else:
                inside, outside = self._follow_imports(source, name)
                found += outside
                names += [located for located in inside if located not in names]
        return found

    def _follow_imports(
        self, file: Path, name: str
    ) -> tuple[list[_ClassName], list[str]]:
        """Return what an imported *name* can mean: names in project files, and full names outside."""
        inside: list[_ClassName] = []
        outside: list[str] = []
        for target in _imported_meanings(self._module(file), name):
            located = self._locate(file, target)
            if located is None:
                outside.append(target)
            else:
                inside.append(located)
        return inside, outside

    def _locate(self, importer: Path, fullname: str) -> _ClassName | None:
        """Return the project file that holds *fullname*, and the name inside it."""
        relative = fullname.lstrip(".")
        level = len(fullname) - len(relative)
        parts = relative.split(".")
        if not level and parts[0] == "protean":
            # Its bases count by name, also when the project holds Protean's source.
            return None
        for end in range(len(parts) - 1, -1 if level else 0, -1):
            if level:
                folder = importer.parents[min(level, len(importer.parents)) - 1]
                module = folder.joinpath(*parts[:end])
                files = [module.with_suffix(".py"), module / "__init__.py"]
                files = [file for file in files if file in self._modules]
            else:
                files = self._files.get(".".join(parts[:end]), [])
            if files:
                nearest = max(files, key=lambda file: _shared_folders(file, importer))
                return nearest, ".".join(parts[end:])
        return None

    def _module(self, file: Path) -> _Module:
        if file not in self._parsed:
            self._parsed[file] = _parse(_read(file))
        return self._parsed[file]


def _alias_meanings(module: _Module, name: str) -> list[str]:
    """Return each name that *name* stands for, when its first part is an alias."""
    head, _, rest = name.partition(".")
    return [".".join(filter(None, [target, rest])) for target in module.aliases[head]]


def _imported_meanings(module: _Module, name: str) -> list[str]:
    """Return each full name that the imports of *module* can give *name*."""
    head, _, rest = name.partition(".")
    if head in module.imports:
        return [".".join(filter(None, [module.imports[head], rest]))]
    return [
        f"{source}{name}" if source.endswith(".") else f"{source}.{name}"
        for source in module.star_imports
    ]


def _is_element_base(fullname: str) -> bool:
    package = fullname.split(".")[0]
    if package == "protean":
        return fullname.rsplit(".", 1)[-1] in _PARENT_BASES
    return package not in _PLAIN_PACKAGES


def _shared_folders(file: Path, importer: Path) -> tuple[int, int]:
    """Rank *file* by the folders it shares with *importer*, and then by its own depth."""
    shared = len(os.path.commonpath([file.parent, importer.parent]))
    return shared, -len(file.parts)


def _module_path(file: Path) -> Path:
    """Return the path that an import names: the folder, for an ``__init__.py``."""
    return file.parent if file.name == "__init__.py" else file.with_suffix("")


def _import_folder(file: Path, module: str) -> str | None:
    """Return the folder that mypy imports *file* from when it names the file *module*."""
    path = _module_path(file)
    parts = tuple(module.split("."))
    if path.parts[-len(parts) :] != parts:
        return None
    return str(path.parents[len(parts) - 1])


def _name_below(file: Path, folders: list[str]) -> str | None:
    """Return the module name of *file* from the first of *folders* that holds it."""
    path = _module_path(file)
    for folder in folders:
        if path.is_relative_to(folder):
            parts = path.relative_to(folder).parts
            return ".".join(parts) if all(map(str.isidentifier, parts)) else None
    return None


def _read(file: Path) -> bytes:
    try:
        return file.read_bytes()
    except OSError:
        return b""


def _parse(source: bytes) -> _Module:
    """Read the names that a file declares, or nothing when it does not parse."""
    parsed = _Module()
    try:
        with warnings.catch_warnings():
            # Python warns about the user's own code here, such as an invalid escape.
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, RecursionError, MemoryError):
        return parsed
    for node in _statements(tree.body):
        if isinstance(node, ast.ClassDef):
            _add_class(parsed, node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            _add_import(parsed, node)
        else:
            _add_alias(parsed, node)
    return parsed


def _statements(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Yield each statement of a body, including those inside an ``if``, ``try`` or ``with``."""
    for node in body:
        if isinstance(node, (ast.If, ast.Try, ast.TryStar, ast.With)):
            yield from _statements(node.body)
            for handler in getattr(node, "handlers", []):
                yield from _statements(handler.body)
            yield from _statements(getattr(node, "orelse", []))
            yield from _statements(getattr(node, "finalbody", []))
        else:
            yield node


def _add_class(parsed: _Module, node: ast.ClassDef) -> None:
    # Each branch of an ``if`` can hold a version of the class. Every version counts.
    declared = parsed.classes.setdefault(node.name, _Class())
    declared.bases += filter(None, map(_dotted_name, node.bases))
    for stmt in _statements(node.body):
        if isinstance(stmt, ast.AnnAssign):
            declared.field_types += _held_types(stmt.annotation)


def _add_import(parsed: _Module, node: ast.Import | ast.ImportFrom) -> None:
    for alias in node.names:
        if isinstance(node, ast.Import):
            # ``import a.b`` binds ``a``, and ``import a.b as c`` binds ``a.b``.
            target = alias.name if alias.asname else alias.name.split(".")[0]
            parsed.imports.setdefault(alias.asname or target, target)
            continue
        source = "." * node.level + (node.module or "")
        if alias.name == "*":
            parsed.star_imports.append(source)
            continue
        target = f"{source}{'.' if node.module else ''}{alias.name}"
        parsed.imports.setdefault(alias.asname or alias.name, target)


def _add_alias(parsed: _Module, node: ast.stmt) -> None:
    """Record ``X = Y``, ``X: TypeAlias = Y`` or ``type X = Y``."""
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        targets, value = [node.target], node.value
    elif isinstance(node, ast.TypeAlias):
        targets, value = [node.name], node.value
    else:
        return
    held = _held_types(value)
    for target in targets:
        if held and isinstance(target, ast.Name):
            parsed.aliases.setdefault(target.id, held)


def _dotted_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Subscript):
        node = node.value
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    return ".".join([node.id, *parts]) if isinstance(node, ast.Name) else None


def _held_types(annotation: ast.expr) -> list[str]:
    """Return each class that *annotation* names outside or inside its containers, as written."""
    held = []
    nodes = [annotation]
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                nodes.append(ast.parse(node.value.strip(), mode="eval").body)
            except (SyntaxError, RecursionError, MemoryError):
                continue
        elif isinstance(node, ast.BinOp):
            nodes += [node.left, node.right]
        elif isinstance(node, ast.Tuple):
            nodes += node.elts
        elif isinstance(node, ast.Subscript):
            container = _dotted_name(node.value) or ""
            if container.rsplit(".", 1)[-1] in _CONTAINERS:
                nodes.append(node.slice)
        elif name := _dotted_name(node):
            held.append(name)
    return held

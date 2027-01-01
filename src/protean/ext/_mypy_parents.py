"""Find the modules that declare the parents of the entities in a module.

mypy reads one file at a time, and a child's file says nothing about its parent.
The plugin needs the parent's module first, to type the child's link.
"""

import ast
import re
import sys
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from mypy.find_sources import InvalidSourceList, SourceFinder
from mypy.fscache import FileSystemCache
from mypy.options import Options

from protean.ext._mypy_identity import project_folders

_CLASS_HEADER = re.compile(
    r"^[ \t]*class\s+(\w+)\s*(?:\[[^\]]*\]\s*)?\(([^)]*)\)", re.MULTILINE
)
_RENAMED_IMPORT = re.compile(r"\b(\w+)\s+as\s+(\w+)")
_ANNOTATION = re.compile(r"^[ \t]+\w+[ \t]*:[ \t]*([^=\n]+)", re.MULTILINE)
_WORD = re.compile(r"\w+")

# The packages whose classes are no aggregate or entity of a project.
_PLAIN_PACKAGES = sys.stdlib_module_names | {"pydantic", "pydantic_core"}
_PARENT_BASES = frozenset({"Aggregate", "Entity"})

# A class, as its module and its name.
type _ClassName = tuple[str, str]


@dataclass
class _Class:
    """A class statement, with each name as its module writes it."""

    bases: list[str]
    field_types: list[str] = field(default_factory=list)


@dataclass
class _Module:
    """The classes of a module, and the full name behind each name it imports."""

    imports: dict[str, str] = field(default_factory=dict)
    classes: dict[str, _Class] = field(default_factory=dict)


@dataclass
class _Text:
    """The words of a file that show whether it can hold a parent."""

    # Each class, or name given by ``as``, with the words that stand behind it.
    names: list[tuple[str, set[str]]]
    classes: set[str]
    annotations: set[str]


class ParentModules:
    """Maps a module to the modules of the aggregates and entities that hold its entities."""

    def __init__(self, root: Path, options: Options) -> None:
        self._root = root
        self._finder = SourceFinder(FileSystemCache(), options)
        self._parents: dict[str, set[str]] | None = None
        # The file and the import folder of each module.
        self._files: dict[str, tuple[Path, str]] = {}
        self._modules: dict[str, _Module] = {}

    def of(self, module: str, path: str) -> list[str]:
        """Return the parent modules of *module*, whose file is *path*."""
        if self._parents is None:
            self._parents = self._read_parents()
        parents = self._parents.get(module)
        # mypy can know the file under another module name than its folder gives.
        # Its parents then have other names too.
        if not parents or self._files[module][0] != Path(path).absolute():
            return []
        base_dir = self._files[module][1]
        return sorted(
            parent for parent in parents if self._files[parent][1] == base_dir
        )

    def _read_parents(self) -> dict[str, set[str]]:
        texts = _read_texts(self._root)
        for path in texts:
            try:
                module, base_dir = self._finder.crawl_up(str(path))
            except InvalidSourceList:
                continue
            self._files.setdefault(module, (path, base_dir))
        candidates = set(_parent_files(texts))
        parents: dict[str, set[str]] = {}
        for module, (path, _) in self._files.items():
            if path not in candidates:
                continue
            for name in self._module(module).classes:
                for child_module, _ in self._children((module, name)):
                    if child_module != module:
                        parents.setdefault(child_module, set()).add(module)
        return parents

    def _children(self, parent: _ClassName) -> Iterator[_ClassName]:
        """Yield each entity that *parent* or one of its base classes holds."""
        if not self._can_be_element(parent):
            return
        for module, name in self._ancestry(parent):
            for written in self._modules[module].classes[name].field_types:
                child = self._resolve(module, written)
                if isinstance(child, tuple) and self._can_be_element(child):
                    yield child

    def _can_be_element(self, name: _ClassName) -> bool:
        """Tell whether the class can be an aggregate or an entity.

        A class from a package outside the project can be one, except a class of
        the standard library or Pydantic.
        """
        for module, class_name in self._ancestry(name):
            for base in self._modules[module].classes[class_name].bases:
                resolved = self._resolve(module, base)
                if not isinstance(resolved, str):
                    continue
                package = resolved.split(".")[0]
                if package == "protean":
                    if resolved.rsplit(".", 1)[-1] in _PARENT_BASES:
                        return True
                elif package not in _PLAIN_PACKAGES:
                    return True
        return False

    def _ancestry(self, name: _ClassName) -> list[_ClassName]:
        """Return the class and each of its base classes that the project declares."""
        found = [name]
        for module, class_name in found:
            for base in self._modules[module].classes[class_name].bases:
                resolved = self._resolve(module, base)
                if isinstance(resolved, tuple) and resolved not in found:
                    found.append(resolved)
        return found

    def _resolve(self, module: str, written: str) -> _ClassName | str | None:
        """Return the class that *module* names *written*.

        Returns the full name as a string when the class is outside the project,
        and ``None`` when the module neither declares nor imports the name.
        """
        seen: set[_ClassName] = set()
        while (module, written) not in seen:
            seen.add((module, written))
            source = self._module(module)
            if written in source.classes:
                return module, written
            head, _, rest = written.partition(".")
            if head not in source.imports:
                return None
            target = ".".join(filter(None, [source.imports[head], rest]))
            owner = self._owning_module(target)
            if owner is None:
                return target
            module, written = owner, target[len(owner) + 1 :]
        return None

    def _owning_module(self, fullname: str) -> str | None:
        """Return the project module that holds *fullname*."""
        owner = fullname
        while "." in owner:
            owner = owner.rsplit(".", 1)[0]
            if owner in self._files:
                return owner
        return None

    def _module(self, name: str) -> _Module:
        if name not in self._modules:
            self._modules[name] = _parse(self._files[name][0], name)
        return self._modules[name]


def _read_texts(root: Path) -> dict[Path, _Text]:
    texts = {}
    for folder, filenames in project_folders(root):
        for filename in filenames:
            if not filename.endswith(".py"):
                continue
            path = folder / filename
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            texts[path] = _text(source)
    return texts


def _text(source: str) -> _Text:
    names = [
        (match[1], set(_WORD.findall(match[2])))
        for match in _CLASS_HEADER.finditer(source)
    ]
    if not names:
        return _Text([], set(), set())
    classes = {name for name, _ in names}
    names += [(match[2], {match[1]}) for match in _RENAMED_IMPORT.finditer(source)]
    annotations = {
        word
        for match in _ANNOTATION.finditer(source)
        for word in _WORD.findall(match[1])
    }
    return _Text(names, classes, annotations)


def _parent_files(texts: dict[Path, _Text]) -> Iterator[Path]:
    """Yield each file whose text shows a parent of an entity in another file.

    The file annotates a field with an element of another file, or subclasses a
    class of another file that holds an element.
    """
    elements = _subclass_names(texts.values(), set(_PARENT_BASES))
    holders = {
        name
        for text in texts.values()
        if not text.annotations.isdisjoint(elements)
        for name, behind in text.names
        if not behind.isdisjoint(elements)
    }
    holders = _subclass_names(texts.values(), holders)
    for path, text in texts.items():
        behind_all = {word for _, behind in text.names for word in behind}
        if not text.annotations.isdisjoint(
            elements - text.classes
        ) or not behind_all.isdisjoint(holders - text.classes):
            yield path


def _subclass_names(texts: Iterable[_Text], names: set[str]) -> set[str]:
    """Return *names* with the name of each class that subclasses one of them."""
    links = [entry for text in texts for entry in text.names]
    while True:
        found = {name for name, behind in links if not behind.isdisjoint(names)}
        if found <= names:
            return names
        names = names | found


def _parse(path: Path, module: str) -> _Module:
    """Read the imports and the classes of a file, or nothing when it does not parse."""
    parsed = _Module()
    try:
        with warnings.catch_warnings():
            # Python warns about the user's own code here, such as an invalid escape.
            warnings.simplefilter("ignore")
            tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return parsed
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in _module_statements(tree.body):
        if isinstance(node, ast.ClassDef):
            parsed.classes[node.name] = _read_class(node)
        else:
            parsed.imports.update(_imported_names(node, package))
    return parsed


def _imported_names(node: ast.stmt, package: str) -> dict[str, str]:
    """Return the full name behind each name that an import statement binds."""
    if isinstance(node, ast.Import):
        # ``import a.b`` binds the package ``a``, and ``import a.b as c`` binds ``a.b``.
        full_names = [
            alias.name if alias.asname else alias.name.split(".")[0]
            for alias in node.names
        ]
        return {
            alias.asname or name: name
            for alias, name in zip(node.names, full_names, strict=True)
        }
    if isinstance(node, ast.ImportFrom):
        source = _import_source(node, package)
        return {
            alias.asname or alias.name: f"{source}.{alias.name}" for alias in node.names
        }
    return {}


def _read_class(node: ast.ClassDef) -> _Class:
    bases = [_dotted_name(base) for base in node.bases]
    field_types = [
        _held_type(stmt.annotation)
        for stmt in node.body
        if isinstance(stmt, ast.AnnAssign)
    ]
    return _Class(list(filter(None, bases)), list(filter(None, field_types)))


def _module_statements(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Yield the statements of a module, including those inside an ``if``."""
    for node in body:
        if isinstance(node, ast.If):
            yield from _module_statements(node.body)
            yield from _module_statements(node.orelse)
        else:
            yield node


def _import_source(node: ast.ImportFrom, package: str) -> str:
    if not node.level:
        return node.module or ""
    parts = package.split(".")
    parts = parts[: len(parts) - node.level + 1]
    return ".".join([*parts, *([node.module] if node.module else [])])


def _dotted_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Subscript):
        node = node.value
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    return ".".join([node.id, *parts]) if isinstance(node, ast.Name) else None


def _held_type(annotation: ast.expr) -> str | None:
    """Return the class in ``X``, ``X | None``, ``Optional[X]`` or ``list[X]``, as written."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except (SyntaxError, ValueError):
            return None
        return _held_type(annotation)
    if isinstance(annotation, ast.BinOp):
        sides = [annotation.left, annotation.right]
        held = [side for side in sides if not _is_none(side)]
        return _held_type(held[0]) if len(held) == 1 else None
    if isinstance(annotation, ast.Subscript):
        container = _dotted_name(annotation.value) or ""
        if container.rsplit(".", 1)[-1] in {"list", "List", "Optional"}:
            return _held_type(annotation.slice)
        return None
    return _dotted_name(annotation)


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None

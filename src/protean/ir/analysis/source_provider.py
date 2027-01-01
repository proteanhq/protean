"""Parsed source of a domain's modules for the IR diagnostic rules."""

from __future__ import annotations

import ast
import logging
import os
from collections.abc import Iterator
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

from protean.utils import folders

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class SourceProvider:
    """Locate, parse and cache the source of a domain's modules.

    ``protean check`` turns a module into an ``ast.Module`` only through this
    provider. It caches every answer, including the ``None`` that means no source
    is available.

    The two ways in resolve source differently on purpose. Both use one cache keyed
    by module name. The first of them to resolve a name sets the answer for that
    name for the rest of the provider's lifetime.

    - :meth:`tree` takes a module name and resolves it the way Python would,
      through ``importlib.util.find_spec``. A rule needs that for a registered
      element, whose ``__module__`` is often outside the domain's package. A
      module that is not importable has no tree. A same-named module earlier on
      ``sys.path`` wins.
    - :meth:`modules` and :meth:`iter_trees` walk the domain's package on disk and
      parse the files they find. They use no import machinery. The walk reads a
      package from the domain's own directory even when the package is not on
      ``sys.path``. The walk also reads it there when an installed package
      shadows it. The walk always replaces what :meth:`tree` may have cached for
      the same name. After the walk, the cache holds the domain's own file in
      either resolution order.

    Every caller depends on two contracts:

    - Fail open: no lookup raises. The provider returns ``None`` for a module that
      it cannot locate, read or parse. The rule that asked for the module skips
      it. The diagnostics pass continues.
    - Read-only trees. Within one provider, every caller for a given module
      receives the same ``ast.Module`` object. Rules must treat it as immutable. A
      change to a tree would corrupt the view of that module for every later rule.

    The analysis reads source as written. That source may differ from the code
    that runs. A module can be patched, generated or shadowed at import time.
    Protean accepts this trade, because source analysis is reproducible and
    runtime inspection is not. One caveat on reproducibility: ``find_spec`` behind
    :meth:`tree` can import a parent package and so run its ``__init__``.

    A provider caches for its own lifetime only. The convention is one instance
    per :class:`~protean.ir.builder.IRBuilder`. The next build in the same process
    then re-reads a module edited between two builds. A provider is not
    thread-safe. Give each thread its own.

    Args:
        domain: The domain whose source the provider reads.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        # Module name -> parsed tree, or None when source is unavailable.
        # Negative results are cached too, so an unresolvable module is
        # attempted exactly once per provider.
        self._trees: dict[str, ast.Module | None] = {}
        # Module name -> the file the cached tree came from, or None when no
        # file was found. The origin also shows whether a cached entry came from
        # the package walk or from name resolution.
        self._origins: dict[str, str | None] = {}
        self._package: tuple[tuple[str, Path], ...] | None = None
        self._module_names: tuple[str, ...] | None = None
        self._paths: dict[str, Path] | None = None

    def tree(self, module_name: str) -> ast.Module | None:
        """Return the parsed source of ``module_name``, or ``None``.

        A module in the domain's package (:meth:`modules`) is parsed from the
        file the walk found, as :meth:`iter_trees` parses it, so the walk takes
        priority over name resolution. ``importlib.util.find_spec`` resolves any
        other module. This method is therefore the entry point for a registered
        element's ``__module__``, which need not live under the domain's
        ``root_path``.

        ``None`` covers every reason source is unavailable: the module does not
        resolve, resolving it raised, it has no file origin (built-in, frozen,
        namespace package), the file cannot be read, or it does not parse. The
        answer is cached either way, so a module is located and parsed at most
        once per provider.
        """
        if module_name in self._trees:
            return self._trees[module_name]

        path = self._package_paths().get(module_name)
        if path is not None:
            return self._tree_at(module_name, path)

        origin = self._resolve(module_name)
        tree = self._parse(origin) if origin is not None else None
        self._origins[module_name] = origin
        self._trees[module_name] = tree
        return tree

    def origin(self, module_name: str) -> str | None:
        """Return the file :meth:`tree` read ``module_name`` from, or ``None``.

        A rule combines this path with a node's line number to locate a
        diagnostic. This method returns that path without a second
        resolution. The path is reported even when the file failed to parse.
        """
        self.tree(module_name)
        return self._origins[module_name]

    @staticmethod
    def _resolve(module_name: str) -> str | None:
        """Return the file a module name resolves to, or ``None``."""
        try:
            spec = find_spec(module_name)
        # ``find_spec`` may import a not-yet-loaded parent package and re-run
        # its ``__init__``, which can raise anything. Skip the module and keep
        # the diagnostics pass going.
        except Exception as exc:  # noqa: BLE001 - a package __init__ can raise anything
            logger.debug("Cannot locate module %s: %r", module_name, exc)
            return None

        origin = getattr(spec, "origin", None) if spec else None
        if not isinstance(origin, str) or not origin:
            return None
        # For a built-in or frozen module, ``origin`` holds a marker string and no
        # file path.
        if origin in ("built-in", "frozen"):
            return None
        return origin

    @staticmethod
    def _parse(path: str | Path) -> ast.Module | None:
        try:
            # Handed bytes, ``ast.parse`` honours a UTF-8 BOM and a PEP 263 coding
            # declaration. Reading the file as UTF-8 text would fail on both.
            return ast.parse(Path(path).read_bytes(), filename=str(path))
        # An unreadable file (OSError), invalid source (SyntaxError, or the
        # ValueError that older Python releases raised for a NUL byte) and
        # parser exhaustion on pathological input (RecursionError,
        # MemoryError) all mean "no tree".
        except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
            return None

    def modules(self) -> tuple[str, ...]:
        """Return the module names in the domain's package, sorted.

        The package is the directory at the domain's ``root_path`` (or the
        directory holding it, when ``root_path`` is a file) plus its
        subdirectories at every depth. The walk leaves out the folders that
        ``Domain.init()`` skips, and a subdirectory holding its own
        ``domain.toml``, ``.domain.toml`` or ``pyproject.toml``, because that is
        a separate domain. Module names
        start from the root directory's name. A relative ``root_path`` resolves
        against the working directory. An empty or missing ``root_path`` gives
        an empty tuple.

        The result is computed once per provider. The method reads and parses no
        file. :meth:`iter_trees` yields the trees. To find the source of one
        registered element, call :meth:`tree` with the element's ``__module__``,
        because elements often live outside ``root_path``.
        """
        if self._module_names is None:
            self._module_names = tuple(name for name, _ in self._walk())
        return self._module_names

    def iter_trees(self) -> Iterator[tuple[str, ast.Module]]:
        """Yield ``(module_name, tree)`` for :meth:`modules`, in that order.

        Each tree is parsed from the file the walk found. The method ignores where
        ``sys.path`` would resolve the name. The domain's own source is analysed
        even when the package is not importable.

        The method skips a module whose source cannot be parsed and never yields a
        ``None`` tree. A rule that iterates the domain's source therefore needs no
        ``None`` check of its own.
        """
        for module_name, path in self._walk():
            tree = self._tree_at(module_name, path)
            if tree is not None:
                yield module_name, tree

    def _tree_at(self, module_name: str, path: Path) -> ast.Module | None:
        """Parse ``path`` as ``module_name`` and cache the tree under that name.

        The path replaces anything :meth:`tree` may have cached for the same name.
        """
        origin = str(path)
        if self._origins.get(module_name) == origin:
            return self._trees[module_name]

        tree = self._parse(path)
        self._origins[module_name] = origin
        self._trees[module_name] = tree
        return tree

    def _package_paths(self) -> dict[str, Path]:
        if self._paths is None:
            self._paths = dict(self._walk())
        return self._paths

    def _walk(self) -> tuple[tuple[str, Path], ...]:
        if self._package is None:
            self._package = self._discover_modules()
        return self._package

    def _discover_modules(self) -> tuple[tuple[str, Path], ...]:
        raw_root = str(self._domain.root_path or "")
        if not raw_root.strip():
            # An empty ``root_path`` would resolve to the current directory and
            # enumerate whatever happens to be there.
            return ()

        root_dir = _package_root_dir(Path(raw_root))
        directories = _package_directories(root_dir)
        if directories is None:
            return ()
        # Module names are relative to the parent of the root directory, so
        # the root directory itself is the top-level package name.
        system_folder_path = root_dir.parent

        found: dict[str, Path] = {}
        for directory in directories:
            package_name = ".".join(directory.relative_to(system_folder_path).parts)
            if not package_name:
                # Only reachable when the root directory is the filesystem
                # root, where there is no package to name.
                continue
            found.update(_package_modules(package_name, directory))

        return tuple((name, found[name]) for name in sorted(found))


def _package_root_dir(root_path: Path) -> Path:
    # ``root_path`` is commonly ``__file__``, and then the package is the
    # directory of that file. Module names start from the parent of the package
    # directory. ``abspath`` adds that parent to a relative ``root_path``. It keeps
    # symlinks, because resolving one would rename the package.
    return Path(os.path.abspath(root_path.parent if root_path.is_file() else root_path))


def _package_directories(root_dir: Path) -> list[Path] | None:
    """Return the root directory and the subdirectories that belong to the domain.

    The walk takes every depth and leaves out the folders ``Domain.init()``
    leaves out: a skipped folder, and a folder with its own config file, which
    is another domain's package. The result is ``None`` when the root directory
    cannot be listed.
    """
    return _walk(root_dir)


def _walk(directory: Path) -> list[Path] | None:
    try:
        entries = sorted(os.listdir(directory))
    except OSError:
        return None
    directories = [directory]
    # Before Python 3.14, the ``Path`` methods raise in a folder that can be listed
    # and cannot be searched. The ``os.path`` functions return ``False``.
    for name in entries:
        subdirectory = directory / name
        if (
            os.path.isdir(subdirectory)
            and not folders.is_skipped(subdirectory)
            and not folders.holds_config(subdirectory)
        ):
            # A folder that vanished after its parent was listed adds nothing.
            directories.extend(_walk(subdirectory) or [])
    return directories


def _package_modules(package_name: str, directory: Path) -> dict[str, Path]:
    """Map module names to the ``.py`` files directly in ``directory``.

    ``__init__.py`` names the package itself.
    """
    found: dict[str, Path] = {}
    try:
        filenames = os.listdir(directory)
    except OSError:  # The directory vanished after it was listed.
        filenames = []
    for filename in filenames:
        path = directory / filename
        if os.path.splitext(filename)[1] != ".py" or not os.path.isfile(path):
            continue
        if filename == "__init__.py":
            found[package_name] = path
        else:
            stem = os.path.splitext(filename)[0]
            found[f"{package_name}.{stem}"] = path
    return found

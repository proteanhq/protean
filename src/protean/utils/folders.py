"""The folders that live domains claim, and the folder rules of ADR-0051.

A domain's folder is the folder of its domain file and every subfolder at any
depth. A subfolder that holds its own config file starts another domain's
folder. ``__pycache__``, a folder whose name starts with ``.``, a folder that
holds ``pyvenv.cfg``, a migrations folder and a symlinked folder lie outside
every folder. A migrations folder holds ``alembic.ini`` or ``script.py.mako``.
"""

import functools
import os
import sys
import weakref
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, NamedTuple, TypeGuard

from protean.exceptions import IncorrectUsageError

if TYPE_CHECKING:
    from protean.domain import Domain

CONFIG_FILES = ("domain.toml", ".domain.toml", "pyproject.toml")

# A folder that holds one of these files belongs to a tool, and its modules are
# no domain's: a virtual environment, or an Alembic migrations folder, whose
# revision files would fail to import without Alembic installed.
TOOL_MARKERS = ("pyvenv.cfg", "alembic.ini", "script.py.mako")

# The resolved folder of each domain that has claimed one, in claim order.
_claims: dict[Path, "Domain"] = {}


# The name of the object that marks one run of a file whose module has no spec.
_RUN_MARK = "__protean_run__"


class _Place(NamedTuple):
    """Where a module file lies, with the links resolved.

    ``directory`` ends with a separator.
    """

    file: Path
    directory: str


class _Load(NamedTuple):
    """One load of a module file. ``run`` is the value of ``_run_of()``."""

    file: str | None
    place: _Place | None
    module: "weakref.ref[ModuleType] | None"
    run: object


# The load that created each element class and each of its bases, recorded when
# the element class is created.
_loads: "weakref.WeakKeyDictionary[type, _Load]" = weakref.WeakKeyDictionary()

# The latest load of each resolved file that created a class or a domain, and the
# files with more than one such load.
_last_loads: dict[Path, _Load] = {}
_loaded_again: set[Path] = set()


class _Seen(NamedTuple):
    """The load of a module that the last ``init()`` saw."""

    run: object
    # ``importlib.reload()`` keeps the names that the file no longer defines, so a
    # reloaded module can hold old objects that its code does not use.
    kept: "weakref.WeakSet[object]"


_seen: "weakref.WeakKeyDictionary[ModuleType, _Seen]" = weakref.WeakKeyDictionary()


class _PlaceOfRun(NamedTuple):
    """The place of one run of a module. ``run`` is the value of ``_run_of()``."""

    file: str
    run: object
    place: _Place


# ``init()`` reads the place of every loaded module, and resolving them all again
# each time would dominate its run time.
_places: "weakref.WeakKeyDictionary[ModuleType, _PlaceOfRun]" = (
    weakref.WeakKeyDictionary()
)


def is_skipped(path: Path) -> bool:
    """Return whether the traversal and every folder rule leave folder *path* alone.

    A marker file in a folder that cannot be searched does not count.
    """
    name = path.name
    return (
        name == "__pycache__"
        or name.startswith(".")
        # Before Python 3.14, the ``Path`` methods raise in a folder that cannot be
        # searched. The ``os.path`` functions return ``False`` on every version.
        or os.path.islink(path)
        or any(os.path.isfile(path / marker) for marker in TOOL_MARKERS)
    )


def holds_config(path: Path) -> bool:
    """Return whether folder *path* holds a domain or project config file.

    The result is ``False`` for a folder that cannot be searched.
    """
    return any(os.path.isfile(path / name) for name in CONFIG_FILES)


def check_reachable(path: Path) -> None:
    """Raise when missing search permission on a folder hides root path *path*.

    A missing path raises nothing when the process can search the folders above
    it that exist.

    Raises:
        PermissionError: The error names the folder that the process cannot
            search.
    """
    try:
        os.stat(path)
    except PermissionError as exc:
        folder = _unsearchable_folder_on(path)
        if folder is None:
            raise
        raise PermissionError(exc.errno, _HIDDEN_ROOT_MESSAGE, str(folder)) from exc
    except (OSError, ValueError):
        return


def _unsearchable_folder_on(path: Path) -> Path | None:
    """Return the first folder the lookup of *path* cannot search, links resolved."""
    path = path.absolute()
    folder = Path(path.anchor)
    names = list(reversed(path.parts[1:]))
    while names:
        try:
            os.stat(os.path.join(folder, "."))
        except PermissionError:
            return folder
        name = names.pop()
        # ``os.path.realpath()`` would drop a folder followed by ``..``, and the
        # lookup needs search permission on that folder too.
        if name == "..":
            folder = folder.parent
        elif os.path.islink(folder / name):
            target = Path(os.readlink(folder / name))
            if target.is_absolute():
                folder = Path(target.anchor)
            names.extend(reversed(target.relative_to(target.anchor).parts))
        else:
            folder = folder / name
    return None


def directories_in(root: Path) -> list[str]:
    """Return *root* and every folder below it that lies in its folder.

    The walk goes depth first and sorts the names in each folder.

    Raises:
        PermissionError: When the process cannot list or search *root* or a
            folder below it that lies in its folder. The error names that
            folder. Also when the walk would enter a folder below *root*, and a
            marker or config file in it is a link whose target the process
            cannot reach. The error names that link.
    """
    _check_readable(root, _ROOT_MESSAGE)
    return _walk(root)


def _walk(folder: Path) -> list[str]:
    directories = [str(folder)]
    # Sorted, so modules load, and enrichers register, in the same order on
    # every filesystem.
    for name in sorted(os.listdir(folder)):
        path = folder / name
        # The skip test comes first, because ``is_dir()`` raises before Python
        # 3.14 for a link into a folder that cannot be searched.
        if not is_skipped(path) and path.is_dir() and not holds_config(path):
            _check_readable(path, _SUBFOLDER_MESSAGE)
            _check_links(path)
            directories.extend(_walk(path))
    return directories


_ROOT_MESSAGE = (
    "Permission denied. Protean cannot list or search the domain folder. "
    "Correct the permissions. Unreadable folder"
)
_HIDDEN_ROOT_MESSAGE = (
    "Permission denied. Protean cannot reach the root path of the domain, because "
    "it cannot search a folder on that path. Correct the permissions. Unreadable "
    "folder"
)
_SUBFOLDER_MESSAGE = (
    "Permission denied. Protean cannot list or search a subfolder of the domain "
    "folder. Correct the permissions. If the subfolder holds no domain code, you "
    "can also move the folder out of the domain folder, or start its name with "
    "'.'. Unreadable folder"
)
_LINK_MESSAGE = (
    "Permission denied. Protean cannot reach the target of a link, so it cannot "
    "tell whether the folder of the link belongs to the domain. Correct the "
    "permissions of the target. If the folder of the link holds no code of this "
    "domain, you can also move the folder out of the domain folder, or start its "
    "name with '.'. Unreachable link"
)


def _check_readable(path: Path, message: str) -> None:
    """Raise ``PermissionError`` when folder *path* cannot be listed or searched."""
    try:
        # A listing needs only read permission. Looking up a name in the folder
        # needs search permission, and ``path / "."`` would drop the dot.
        os.stat(os.path.join(path, "."))
        os.listdir(path)
    except PermissionError as exc:
        raise PermissionError(exc.errno, message, str(path)) from exc


def _check_links(path: Path) -> None:
    """Raise ``PermissionError`` when a marker or config file of *path* links out of reach."""
    for name in (*TOOL_MARKERS, *CONFIG_FILES):
        try:
            os.stat(path / name)
        except PermissionError as exc:
            raise PermissionError(exc.errno, _LINK_MESSAGE, str(path / name)) from exc
        except OSError:
            # A missing file, or a link whose target does not exist, marks nothing.
            continue


@functools.lru_cache(maxsize=4096)
def contains(root: Path, directory: Path) -> bool:
    """Return whether the folder rooted at *root* holds folder *directory*.

    *root* is resolved. A skipped folder or a folder with a config file
    between them puts *directory* outside.
    """
    try:
        parts = directory.relative_to(root).parts
    except ValueError:
        return False
    current = root
    for part in parts:
        current = current / part
        if is_skipped(current) or holds_config(current):
            return False
    return True


@functools.lru_cache(maxsize=4096)
def _real(path: Path) -> Path:
    return path.resolve()


def _clear_caches() -> None:
    # A folder can gain a config file or a link while the process runs, and a
    # claim or a release reads the tree again.
    contains.cache_clear()
    _real.cache_clear()


def module_file(module_name: str) -> str | None:
    """Return the file of the module named *module_name*, or ``None`` for none."""
    return _file_of(sys.modules.get(module_name))


def _file_of(module: object) -> str | None:
    file = getattr(module, "__file__", None)
    return file if isinstance(file, str) else None


def real_module_file(module: object) -> Path | None:
    """Return the file of *module* with its links resolved, or ``None`` for none."""
    place = _place_of(module)
    return None if place is None else place.file


def _place_of(module: object) -> _Place | None:
    file = _file_of(module)
    if file is None:
        return None
    if not is_module(module):
        return _resolve_place(file)
    run = _run_of(module)
    known = _places.get(module)
    if known is None or known.file != file or known.run is not run:
        known = _places[module] = _PlaceOfRun(file, run, _resolve_place(file))
    return known.place


def _resolve_place(file: str) -> _Place:
    # ``_real()`` may hold the target a link had before the module was reloaded.
    path = Path(file)
    directory = path.parent.resolve()
    real = path.resolve() if path.is_symlink() else directory / path.name
    return _Place(real, _with_separator(directory))


def _with_separator(directory: Path) -> str:
    return os.path.join(directory, "")


def domain_of_file(file: str | None) -> "Domain | None":
    """Return the live domain whose folder holds *file*, or ``None``.

    The nearest folder above *file* that resolves to a claimed folder decides.
    A symlinked folder between the two puts *file* outside, as the traversal
    follows no symlinked folder.
    """
    if file is None or not _claims:
        return None
    directory = Path(os.path.abspath(file)).parent
    for ancestor in (directory, *directory.parents):
        root = _real(ancestor)
        domain = _claims.get(root)
        if domain is not None:
            # The names below ``ancestor`` are the names below ``root``, so
            # ``contains`` sees each link as a link.
            inner = root.joinpath(*directory.relative_to(ancestor).parts)
            return domain if contains(root, inner) else None
    return None


def real_file(file: str | None) -> Path | None:
    """Return *file* with its links resolved, or ``None`` for none."""
    return None if file is None else _real(Path(file))


def class_file(cls: type) -> str | None:
    """Return the file of the module that created *cls*, or ``None`` for none."""
    return record_load(cls).file


def record_load(cls: type) -> _Load:
    """Return the load that created *cls*, and record it on the first call.

    A module imported again under the same name gives a new module, and the load
    of an older class stays its own.
    """
    load = _loads.get(cls)
    if load is None:
        load = _loads[cls] = record_module_load(cls.__module__)
    return load


def record_module_load(module_name: str) -> _Load:
    """Return the load of the module now named *module_name*, and record it."""
    module = sys.modules.get(module_name)
    if isinstance(module, ModuleType) and getattr(module, "__spec__", None) is None:
        vars(module).setdefault(_RUN_MARK, object())
    load = _Load(
        _file_of(module),
        _place_of(module),
        weakref.ref(module) if isinstance(module, ModuleType) else None,
        _run_of(module),
    )
    if load.place is not None:
        file = load.place.file
        last = _last_loads.get(file)
        if last is not None and not is_same_load(last, load):
            _loaded_again.add(file)
        _last_loads[file] = load
    return load


def _run_of(module: object) -> object:
    """Return the object that identifies the run of its file that filled *module*.

    ``importlib.reload()`` gives a module a new spec. IPython's ``%run`` clears the
    namespace of a module with no spec and fills it again, which drops the mark.
    """
    spec = getattr(module, "__spec__", None)
    return getattr(module, _RUN_MARK, None) if spec is None else spec


def is_same_load(one: _Load, other: _Load) -> bool:
    """Return whether *one* and *other* are the same load."""
    # Each call to ``weakref.ref()`` on a module returns the same object, and the
    # loads keep that object after the module is gone.
    return one.module is other.module and one.run is other.run


def is_loaded_again(load: _Load) -> bool:
    """Return whether the file of *load* has had more than one load."""
    return load.place is not None and load.place.file in _loaded_again


def reloaded_modules(domain: "Domain") -> list[ModuleType]:
    """Return the modules in the folder of *domain* reloaded since the last ``init()``.

    The caller passes each one to ``record_kept()``.
    """
    reloaded = []
    for module in list(sys.modules.values()):
        if not is_module(module):
            continue
        seen = _seen.get(module)
        if seen is None:
            changed = _loaded_again and real_module_file(module) in _loaded_again
        else:
            changed = seen.run is not _run_of(module)
        if changed and domain_of_file(_file_of(module)) is domain:
            reloaded.append(module)
        elif seen is None:
            record_kept(module, ())
    return reloaded


def record_kept(module: ModuleType, kept: Iterable[object]) -> None:
    """Record the old objects that *module* already held when its load was first seen."""
    _seen[module] = _Seen(_run_of(module), weakref.WeakSet(kept))


def is_kept(module: ModuleType, value: object) -> bool:
    """Return whether ``record_kept()`` recorded *value* for the load *module* has now."""
    return value in _seen[module].kept


def is_replaced(module: ModuleType) -> bool:
    """Return whether another module is the latest load of the file of *module*."""
    file = real_module_file(module)
    last = None if file is None else _last_loads.get(file)
    return last is not None and last.module is not weakref.ref(module)


def is_module(module: object) -> TypeGuard[ModuleType]:
    """Return whether the type of *module* is ``ModuleType`` or a subclass of it."""
    # ``cffi`` enters objects that pass ``isinstance()`` as a module, have no
    # ``__name__`` and take no weak reference.
    return issubclass(type(module), ModuleType)


def classes_in_folder(domain: "Domain") -> list[type]:
    """Return each recorded class whose module file lies in the folder of *domain*."""
    roots = _claimed_by(domain)
    by_file: dict[str | None, list[type]] = {}
    for cls, load in list(_loads.items()):
        if _may_hold(roots, load.place):
            by_file.setdefault(load.file, []).append(cls)
    return [
        cls
        for file, classes in by_file.items()
        if domain_of_file(file) is domain
        for cls in classes
    ]


def modules_in_folder(domain: "Domain") -> dict[str, ModuleType]:
    """Return the modules in ``sys.modules`` whose file lies in the folder of *domain*."""
    roots = _claimed_by(domain)
    return {
        name: module
        for name, module in list(sys.modules.items())
        if is_module(module)
        and _may_hold(roots, _place_of(module))
        and domain_of_file(_file_of(module)) is domain
    }


def _claimed_by(domain: "Domain") -> tuple[str, ...]:
    return tuple(
        _with_separator(root) for root, held in _claims.items() if held is domain
    )


def _may_hold(roots: tuple[str, ...], place: _Place | None) -> bool:
    """Return whether *place* lies in or below one of the folders *roots*.

    ``domain_of_file()`` decides whether the folder holds it. This check reads
    no file, so it rules out most modules cheaply.
    """
    return place is not None and place.directory.startswith(roots)


def from_earlier_loads(classes: Iterable[type]) -> set[type]:
    """Return the classes whose module file was loaded again or deleted since.

    When ``sys.modules`` holds no module from a file that exists, as after
    ``runpy.run_path()``, the classes of its last recorded load are current.
    """
    # Most modules are loaded once. Their classes skip the index, which resolves
    # the file of every loaded module.
    unsure = [cls for cls in classes if not _is_module_unchanged(cls)]
    if not unsure:
        return set()
    loaded = _modules_by_file()
    return {cls for cls in unsure if _is_from_earlier_load(cls, loaded)}


def _is_module_unchanged(cls: type) -> bool:
    """Return whether the module that created *cls* still has that load and name."""
    load = record_load(cls)
    module = sys.modules.get(cls.__module__)
    return (
        module is not None
        and load.module is not None
        and load.module() is module
        and _file_of(module) == load.file
        and _holds(module, cls)
    )


def _modules_by_file() -> dict[Path | None, list[ModuleType]]:
    loaded: dict[Path | None, list[ModuleType]] = {}
    for module in list(sys.modules.values()):
        loaded.setdefault(real_module_file(module), []).append(module)
    return loaded


def _is_from_earlier_load(
    cls: type, loaded: dict[Path | None, list[ModuleType]]
) -> bool:
    load = record_load(cls)
    if load.place is None:
        return False
    file = load.place.file
    modules = loaded.get(file, [])
    if not modules:
        return not is_same_load(_last_loads[file], load) or not file.exists()
    # The traversal can keep an earlier load in ``sys.modules`` under another
    # name, so the module under the class's own name decides when it is there.
    named = sys.modules.get(cls.__module__)
    modules = [module for module in modules if module is named] or modules
    return not any(_holds(module, cls) for module in modules)


def _holds(module: ModuleType, cls: type) -> bool:
    """Return whether the load that *module* has now created *cls*."""
    load = record_load(cls)
    if load.module is not None and load.module() is module:
        # ``importlib.reload()`` keeps the module object and the names the file
        # no longer defines.
        return _run_of(module) is load.run
    # ``multiprocessing`` copies the main script into a second module object,
    # and a module can put a wrapper of itself in ``sys.modules``.
    named: object = module
    for name in cls.__qualname__.split("."):
        named = getattr(named, name, None)
    return named is cls or getattr(module, cls.__name__, None) is cls


def domain_of_class(cls: type) -> "Domain | None":
    """Return the live domain whose folder holds the module file of *cls*."""
    file = class_file(cls)
    if not _claims:
        return None
    return domain_of_file(file)


def claim(domain: "Domain", root: Path) -> None:
    """Record *root* as the folder of *domain*.

    Raises:
        IncorrectUsageError: When *root* overlaps the folder of another live
            domain. The message names that domain.
    """
    _clear_caches()
    for other_root, other in _claims.items():
        if other is domain:
            continue
        if contains(other_root, root) or contains(root, other_root):
            # A module imported again builds a second domain of the same name.
            holder = (
                f"another domain named `{other.name}`"
                if other.name == domain.name
                else f"domain `{other.name}`"
            )
            raise IncorrectUsageError(
                f"Domain `{domain.name}` cannot claim folder `{root}`, because "
                f"{holder} holds folder `{other_root}`. A folder "
                f"belongs to one domain. Close domain `{other.name}` first, or "
                f"start a domain's own folder with a `domain.toml` file."
            )
    release(domain)
    _claims[root] = domain


def release(domain: "Domain") -> None:
    """Remove the folder claim of *domain*, if it holds one."""
    for root in [root for root, held in _claims.items() if held is domain]:
        del _claims[root]
    _clear_caches()


def claimed_folders() -> list[tuple[Path, "Domain"]]:
    """Return each claimed folder with the domain that holds it."""
    return list(_claims.items())

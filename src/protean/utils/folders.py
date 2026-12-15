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
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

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

# The module file of each element class, recorded when the class is created.
_class_files: "weakref.WeakKeyDictionary[type, str | None]" = (
    weakref.WeakKeyDictionary()
)

# The module that created each element class, and the spec it had then.
# ``importlib.reload()`` keeps the module object and gives it a new spec.
_class_loads: "weakref.WeakKeyDictionary[type, tuple[weakref.ref[ModuleType], object]]" = weakref.WeakKeyDictionary()


def is_skipped(path: Path) -> bool:
    """Return whether the traversal and every folder rule leave folder *path* alone."""
    name = path.name
    return (
        name == "__pycache__"
        or name.startswith(".")
        or path.is_symlink()
        or any((path / marker).is_file() for marker in TOOL_MARKERS)
    )


def holds_config(path: Path) -> bool:
    """Return whether folder *path* holds a domain or project config file."""
    return any((path / name).is_file() for name in CONFIG_FILES)


def directories_in(root: Path) -> list[str]:
    """Return *root* and every folder below it that lies in its folder.

    The walk goes depth first and sorts the names in each folder.
    """
    directories = [str(root)]
    # Sorted, so modules load, and enrichers register, in the same order on
    # every filesystem.
    for name in sorted(os.listdir(root)):
        path = root / name
        if path.is_dir() and not is_skipped(path) and not holds_config(path):
            directories.extend(directories_in(path))
    return directories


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
    module = sys.modules.get(module_name)
    file = getattr(module, "__file__", None)
    return file if isinstance(file, str) else None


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


def class_file(cls: type) -> str | None:
    """Return the file of the module that created *cls*, or ``None`` for none.

    The first call records the file. A module imported again under the same
    name gives a new module, and the file of an older class stays its own.
    """
    try:
        return _class_files[cls]
    except KeyError:
        file = _class_files[cls] = module_file(cls.__module__)
        module = sys.modules.get(cls.__module__)
        if module is not None:
            _class_loads[cls] = (weakref.ref(module), _spec_of(module))
        return file


def _spec_of(module: ModuleType) -> object:
    # IPython's ``%run`` builds a module with no ``__spec__``.
    return getattr(module, "__spec__", None)


def is_from_earlier_load(cls: type) -> bool:
    """Return whether the module file that created *cls* was loaded again since.

    ``sys.modules`` then holds a later load of the file. A class whose file no
    module in ``sys.modules`` comes from is from no earlier load.
    """
    file = class_file(cls)
    load = _class_loads.get(cls)
    if file is None or load is None:
        return False
    module, spec = load[0](), load[1]
    named = sys.modules.get(cls.__module__)
    if named is not None and module_file(cls.__module__) == file:
        return named is not module or _spec_of(named) is not spec
    # The later load can have another name, as when a test imports the file by path.
    loads = [
        other
        for other in list(sys.modules.values())
        if isinstance(other_file := getattr(other, "__file__", None), str)
        and _real(Path(other_file)) == _real(Path(file))
    ]
    return bool(loads) and not any(
        other is module and _spec_of(other) is spec for other in loads
    )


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

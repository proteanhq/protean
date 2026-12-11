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
    """Return *root* and every folder below it that lies in its folder, sorted."""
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

    Both paths are resolved. A skipped folder or a folder with a config file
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
def _resolved_dir(file: str) -> Path:
    return Path(file).resolve().parent


def module_file(module_name: str) -> str | None:
    """Return the file of the module named *module_name*, or ``None`` for none."""
    module = sys.modules.get(module_name)
    file = getattr(module, "__file__", None)
    return file if isinstance(file, str) else None


def domain_of_file(file: str | None) -> "Domain | None":
    """Return the live domain whose folder holds *file*, or ``None``."""
    if file is None or not _claims:
        return None
    directory = _resolved_dir(file)
    for root, domain in _claims.items():
        if contains(root, directory):
            return domain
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
        return file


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
    for other_root, other in _claims.items():
        if other is domain:
            continue
        if contains(other_root, root) or contains(root, other_root):
            raise IncorrectUsageError(
                f"Domain `{domain.name}` cannot claim folder `{root}`, because "
                f"domain `{other.name}` holds folder `{other_root}`. A folder "
                f"belongs to one domain. Close domain `{other.name}` first, or "
                f"start a domain's own folder with a `domain.toml` file."
            )
    release(domain)
    _claims[root] = domain


def release(domain: "Domain") -> None:
    """Remove the folder claim of *domain*, if it holds one."""
    for root in [root for root, held in _claims.items() if held is domain]:
        del _claims[root]


def claimed_folders() -> list[tuple[Path, "Domain"]]:
    """Return each claimed folder with the domain that holds it."""
    return list(_claims.items())

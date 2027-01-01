"""Claim a domain's folder at ``init()`` and assign the classes it holds (ADR-0051)."""

from __future__ import annotations

import logging
import sys
import warnings
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, TypeGuard

from protean._deprecation import external_stacklevel
from protean.domain.validation import check_created_classes
from protean.exceptions import IncorrectUsageError
from protean.utils import DomainObjects, folders
from protean.utils.class_form import (
    HELD_BY,
    collect_created,
    folder_candidates,
    referenced_classes,
    refuse_other_owners,
)

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def claim_and_assign(domain: Domain) -> None:
    """Claim the domain's folder, import its modules and register its classes.

    A domain whose ``root_path`` names no directory claims nothing and logs a
    warning.

    Raises:
        IncorrectUsageError: When the folder overlaps another live domain's
            folder, when another live domain holds a class in the folder, or
            when the domain or a module in its folder still holds a class or a
            domain from an earlier load.
        ConfigurationError: When the traversal created a concrete class with no
            domain whose module lies outside the domain's root folder and
            outside every other live domain's folder.
        PermissionError: When the process cannot read a folder or reach a link,
            as in [`init`][protean.domain.Domain.init].
    """
    folders.check_reachable(Path(domain.root_path))
    root = domain._root_dir()
    if not root.is_dir():
        logger.warning(
            "Root path '%s' of domain '%s' is not a directory; the domain "
            "claims no folder and imports no modules",
            domain.root_path,
            domain.name,
        )
        return

    folders.claim(domain, root.resolve())
    domain._folder_assigned = False
    try:
        with collect_created() as created:
            try:
                domain._traverse()
            finally:
                # A retry after a failed ``init()`` imports no module twice, so
                # the classes the failed traversal created are checked again.
                domain._unchecked_classes.extend(created)
        _assign(domain)
        check_created_classes(domain, domain._unchecked_classes)
    except BaseException:
        # A failed ``init()`` leaves the folder free, so a fix and a retry, or
        # another domain, can claim it. A claim left behind would also exempt
        # the folder's classes from every later domain's check.
        folders.release(domain)
        raise
    domain._unchecked_classes = []
    domain._folder_assigned = True


def _assign(domain: Domain) -> None:
    """Register each class with no domain whose module file lies in the folder.

    A class from an earlier load of its module file stays out, and one
    ``RuntimeWarning`` names the modules of such classes.

    Raises:
        IncorrectUsageError: When a class in the folder gets another domain
            from its class statement, a base class, a linked class or a
            registration, or when the domain or a module in its folder still
            holds a class or a domain from an earlier load.
    """
    mapped = {id(cls) for cls in domain._events_and_commands.values()}
    for cls in _current_classes(domain):
        refuse_other_owners(cls, domain)
        holder = cls.__dict__.get(HELD_BY)
        if holder is domain:
            continue
        if holder is not None and not holder._closed and not _shared_kind(cls):
            raise IncorrectUsageError(
                f"`{cls.__name__}` lies in the folder of domain `{domain.name}` "
                f"and is registered in domain `{holder.name}`. An element "
                f"belongs to one domain."
            )
        element_type = getattr(cls, "element_type", None)
        if element_type not in list(DomainObjects):
            continue
        # An event the domain mapped from another system stays out of the
        # registry (ADR-0051 decision 9).
        if id(cls) in mapped and not cls.meta_.part_of:  # type: ignore[attr-defined]
            continue
        domain._register_element(element_type, cls)


def _current_classes(domain: Domain) -> list[type]:
    """Return the candidates in the folder, without those from an earlier load.

    Raises:
        IncorrectUsageError: When the domain or a module in the folder still
            holds a class or a domain from an earlier load.
    """
    in_folder = folders.classes_in_folder(domain)
    old = folders.from_earlier_loads(in_folder)
    current = [cls for cls in in_folder if cls not in old]
    if old:
        _refuse_old_classes_held(domain, old)
        _refuse_old_references(current, old)
    for module in folders.reloaded_modules(domain):
        folders.record_kept(module, _old_values(module, domain, old))
    if old or folders.is_loaded_again(domain._created_by):
        _refuse_old_imports(domain, old)

    inside = set(in_folder)
    candidates = [cls for cls in folder_candidates() if cls in inside]
    left_out = [cls for cls in candidates if cls in old]
    if left_out:
        _warn_left_out(domain, left_out, current)
    return [cls for cls in candidates if cls not in old]


def _refuse_old_classes_held(domain: Domain, old: set[type]) -> None:
    for records in domain.registry._elements.values():
        for record in records.values():
            cls = record.cls
            if cls in old:
                raise IncorrectUsageError(
                    f"Domain `{domain.name}` holds `{cls.__name__}` from an "
                    f"earlier load of `{cls.__module__}`. Reload the module that "
                    f"creates the domain too, or restart the process."
                )


def _refuse_old_references(current: list[type], old: set[type]) -> None:
    for cls in current:
        for referred in referenced_classes(cls):
            if referred in old:
                raise IncorrectUsageError(
                    f"`{cls.__name__}` refers to `{referred.__name__}` from an "
                    f"earlier load of `{referred.__module__}`. Reload "
                    f"`{cls.__module__}` too, or restart the process."
                )


def _refuse_old_imports(domain: Domain, old: set[type]) -> None:
    """Raise when a module that was not reloaded holds an old class, domain or module.

    A function body can use such a class, and a class can be registered with such
    a domain. ``sys.modules`` can hold an earlier load of a file under another
    name, and that module is left alone.
    """
    for name, module in sorted(folders.modules_in_folder(domain).items()):
        if _is_earlier_load(module):
            continue
        for value in _old_values(module, domain, old):
            if folders.is_kept(module, value):
                continue
            if isinstance(value, type):
                held = (
                    f"`{value.__name__}` from an earlier load of `{value.__module__}`"
                )
            elif isinstance(value, ModuleType):
                held = f"module `{value.__name__}` from an earlier load"
            else:
                held = f"domain `{value.name}` from an earlier load of its module"
            raise IncorrectUsageError(
                f"Module `{name}` refers to {held}. Reload `{name}` too, or "
                f"restart the process."
            )


def _old_values(
    module: ModuleType, domain: Domain, old: set[type]
) -> list[type | ModuleType | Domain]:
    """Return what *module* holds of an earlier load.

    That is each class in *old*, each domain that *domain* replaced, unless
    *module* is the domain's own file, and each module from an earlier load that
    holds such a class or domain, directly or through another such module.
    """
    is_domain_file = folders.real_file(module.__file__) == Path(domain._created_in)
    return [
        value
        for value in list(vars(module).values())
        if (isinstance(value, type) and value in old)
        or _is_old_module(value, domain, old)
        or (not is_domain_file and _is_replaced_by(value, domain))
    ]


def _is_old_module(
    value: object, domain: Domain, old: set[type], visited: set[int] | None = None
) -> TypeGuard[ModuleType]:
    if not folders.is_module(value) or not _is_earlier_load(value):
        return False
    visited = set() if visited is None else visited
    if id(value) in visited:
        return False
    visited.add(id(value))
    return any(
        (isinstance(held, type) and held in old)
        or _is_replaced_by(held, domain)
        or _is_old_module(held, domain, old, visited)
        for held in list(vars(value).values())
    )


def _is_earlier_load(module: ModuleType) -> bool:
    """Return whether another module is the latest load of the file of *module*.

    A file that created no class and no domain has no recorded load, so another
    module of the same file under the name of *module* in ``sys.modules`` counts
    too.
    """
    if folders.is_replaced(module):
        return True
    latest = sys.modules.get(module.__name__)
    file = folders.real_module_file(module)
    return (
        latest is not module
        and file is not None
        and folders.real_module_file(latest) == file
    )


def _is_replaced_by(value: object, domain: Domain) -> TypeGuard[Domain]:
    """Return whether *value* is the closed domain of an earlier load of *domain*'s file."""
    from protean.domain import Domain  # noqa: PLC0415

    # A reload of the file also replaces a ``Domain`` subclass that it declares.
    return (
        isinstance(value, Domain)
        and value is not domain
        and value._closed
        and value._created_in == domain._created_in
        and not folders.is_same_load(value._created_by, domain._created_by)
        and value._root_dir() == domain._root_dir()
    )


def _warn_left_out(domain: Domain, left_out: list[type], current: list[type]) -> None:
    modules = ", ".join(
        f"`{name}`" for name in sorted({c.__module__ for c in left_out})
    )
    latest = {_declared_as(cls) for cls in current}
    missing = ", ".join(
        f"`{name}`"
        for name in sorted(
            cls.__name__ for cls in left_out if _declared_as(cls) not in latest
        )
    )
    warnings.warn(
        f"Domain `{domain.name}` left out classes from an earlier load of "
        f"{modules}. "
        + (f"The latest load has no {missing}. " if missing else "")
        + "Reloading domain modules is not advised, because a module that is "
        "not reloaded keeps the old classes. Restart the process if the domain "
        "behaves unexpectedly.",
        RuntimeWarning,
        stacklevel=external_stacklevel(),
    )


def _declared_as(cls: type) -> tuple[Path | None, str]:
    """Return the resolved file that declares *cls* and the name it has there."""
    return folders.real_file(folders.class_file(cls)), cls.__qualname__


def _shared_kind(cls: type) -> bool:
    """Return whether *cls* is a value object with no ``part_of``.

    Another domain registers such a class as shared when it names the class
    before this domain claims the folder that holds it.
    """
    element_type = getattr(cls, "element_type", None)
    return element_type == DomainObjects.VALUE_OBJECT and not getattr(
        cls.meta_,  # type: ignore[attr-defined]
        "part_of",
        None,
    )

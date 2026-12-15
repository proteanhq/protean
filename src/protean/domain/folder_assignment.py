"""Claim a domain's folder at ``init()`` and assign the classes it holds (ADR-0051)."""

from __future__ import annotations

import logging
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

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

_PACKAGE = str(Path(__file__).resolve().parents[1])


def claim_and_assign(domain: Domain) -> None:
    """Claim the domain's folder, import its modules and register its classes.

    A domain whose ``root_path`` names no directory claims nothing and logs a
    warning.

    Raises:
        IncorrectUsageError: When the folder overlaps another live domain's
            folder, or when another live domain holds a class in the folder.
        ConfigurationError: When the traversal created a concrete class with no
            domain whose module lies outside the domain's root folder and
            outside every other live domain's folder.
    """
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
    except Exception:
        # A failed ``init()`` leaves the folder free, so a fix and a retry, or
        # another domain, can claim it.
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
            registration, or when the domain or one of its classes holds a
            class from an earlier load.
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
    """Return the classes in the folder, without those from an earlier load.

    Raises:
        IncorrectUsageError: When the domain or one of the returned classes
            holds a class from an earlier load.
    """
    in_folder = [
        cls for cls in folder_candidates() if folders.domain_of_class(cls) is domain
    ]
    current = []
    left_out = []
    for cls in in_folder:
        if not folders.is_from_earlier_load(cls):
            current.append(cls)
        elif cls.__dict__.get(HELD_BY) is domain:
            raise IncorrectUsageError(
                f"Domain `{domain.name}` holds `{cls.__name__}` from an earlier "
                f"load of `{cls.__module__}`. Reload the module that creates the "
                f"domain too, or restart the process."
            )
        else:
            left_out.append(cls)
    for cls in current:
        for referred in referenced_classes(cls):
            if folders.is_from_earlier_load(referred):
                raise IncorrectUsageError(
                    f"`{cls.__name__}` refers to `{referred.__name__}` from an "
                    f"earlier load of `{referred.__module__}`. Reload "
                    f"`{cls.__module__}` too, or restart the process."
                )
    if left_out:
        modules = ", ".join(
            f"`{name}`" for name in sorted({c.__module__ for c in left_out})
        )
        warnings.warn(
            f"Domain `{domain.name}` left out classes from an earlier load of "
            f"{modules}. Reloading domain modules is not advised, because a "
            f"module that is not reloaded keeps the old classes. Restart the "
            f"process if the domain behaves unexpectedly.",
            RuntimeWarning,
            skip_file_prefixes=(_PACKAGE,),
        )
    return current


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

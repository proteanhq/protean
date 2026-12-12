"""Claim a domain's folder at ``init()`` and assign the classes it holds (ADR-0051)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from protean.domain.validation import check_created_classes
from protean.exceptions import IncorrectUsageError
from protean.utils import DomainObjects, folders
from protean.utils.class_form import (
    HELD_BY,
    collect_created,
    folder_candidates,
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

    Raises:
        IncorrectUsageError: When a class in the folder gets another domain
            from its class statement, a base class, a linked class or a
            registration.
    """
    mapped = {id(cls) for cls in domain._events_and_commands.values()}
    for cls in folder_candidates():
        if folders.domain_of_class(cls) is not domain:
            continue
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

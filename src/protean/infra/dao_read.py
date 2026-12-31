"""Read operations of the `DAO` service.

Each function reads the entity class's rows in the session that
`DAO.session_scope` picks. Rows become entities after the ``session_scope``
block exits.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast

from protean.core.entity import BaseEntity
from protean.exceptions import (
    ObjectNotFoundError,
    TooManyObjectsError,
)
from protean.fields.resolved import identity_value
from protean.port.dao import RawQueryDAOPort
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q
from protean.utils.reflection import id_field

if TYPE_CHECKING:
    from protean.core.projection import BaseProjection
    from protean.core.queryset import ResultSet
    from protean.infra.dao import DAO

logger = logging.getLogger(__name__)


def _to_entities(dao: DAO, items: list[Any]) -> list[BaseEntity | BaseProjection]:
    """Convert model rows to entities or projections and mark each retrieved.

    Each aggregate is replaced by the instance the Unit of Work already tracks,
    if any.
    """
    entities: list[BaseEntity | BaseProjection] = []
    for item in items:
        entity = dao.database_model_cls.to_entity(item)
        entity.state_.mark_retrieved()
        if isinstance(entity, BaseEntity):
            entities.append(dao.track(entity))
        else:
            entities.append(entity)
    return entities


def fetch(
    dao: DAO,
    criteria: Q,
    *,
    offset: int = 0,
    limit: int = 10,
    order_by: Sequence[str] = (),
    with_total: bool = True,
    fields: list[str] | None = None,
) -> ResultSet:
    """Return one page of the entities that match ``criteria``.

    ``criteria`` holds stored names, and ``order_by`` and ``fields`` hold
    domain names. With ``fields`` set, ``items`` holds read-only `Record`
    objects with those fields, and nothing is tracked in the Unit of Work. An
    empty ``fields`` selects nothing, as ``QuerySet.only()`` with no names
    does. With ``with_total`` set to ``False``, the adapter may skip computing
    ``total``.
    """
    # An empty selection means full entities, as in ``QuerySet.only()``.
    fields = fields or None
    names = dao.query_names
    with dao.session_scope() as session:
        results = dao._adapter.filter(
            session,
            criteria,
            offset=offset,
            limit=limit,
            order_by=names.stored_sort_keys(order_by),
            with_total=with_total,
            fields=None if fields is None else [names.stored_name(f) for f in fields],
        )

    if fields is not None:
        results.items = dao.database_model_cls.to_records(results.items, fields)
    else:
        results.items = _to_entities(dao, results.items)
    return results


def count(dao: DAO, criteria: Q) -> int:
    """Return the number of rows that match ``criteria``, which holds stored names."""
    with dao.session_scope() as session:
        return dao._adapter.count(session, criteria)


def raw(dao: DAO, query: Any, data: Any = None) -> ResultSet:
    """Run ``query`` through the adapter's ``raw`` and return the entities.

    Raises:
        IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
        NotSupportedError: The provider does not declare ``RAW_QUERIES``, or
            the adapter cannot bind ``data`` and ``data`` is not empty.
    """
    dao.provider._require(DatabaseCapabilities.RAW_QUERIES, "raw queries")

    with dao.session_scope() as session:
        results = cast(RawQueryDAOPort, dao._adapter).raw(session, query, data)

    results.items = _to_entities(dao, results.items)
    return results


def get(dao: DAO, identifier: Any) -> BaseEntity:
    """Return the one entity whose identity is ``identifier``.

    ``identifier`` may be the text form of a ``UUID`` identity, or of an added
    ``id`` on an ``integer`` domain.

    Raises:
        ObjectNotFoundError: No entity has the identifier.
        TooManyObjectsError: More than one entity has the identifier.
        ValidationError: The identifier field holds a ``UUID`` and ``identifier``
            is not a UUID, or it is the added ``id`` on an ``integer`` domain and
            ``identifier`` is neither an ``int`` nor digit text. ``None`` does
            not raise it.
    """
    logger.debug(
        f"Lookup `{dao.entity_cls.__name__}` object with identifier {identifier}"
    )

    entity_id_field = id_field(dao.entity_cls)
    assert entity_id_field is not None, (
        f"`{dao.entity_cls.__name__}` does not have an identity field"
    )
    assert entity_id_field.field_name is not None
    # The stored identity has the form the identifier field holds, so text
    # finds a ``UUID`` or an integer identity.
    identifier = identity_value(entity_id_field, identifier)
    filters = {
        entity_id_field.field_name: identifier,
    }

    results = dao.query.filter(**filters).all()
    if not results:
        raise ObjectNotFoundError(
            f"`{dao.entity_cls.__name__}` object with identifier {identifier} "
            f"does not exist."
        )

    if len(results) > 1:
        raise TooManyObjectsError(
            f"More than one object of `{dao.entity_cls.__name__}` exist with identifier {identifier}",
        )

    result: BaseEntity | None = results.first
    assert result is not None
    return result


def find_by(dao: DAO, **kwargs: Any) -> BaseEntity:
    """Return the one entity whose attributes equal ``kwargs``.

    Raises:
        ObjectNotFoundError: No entity matches.
        TooManyObjectsError: More than one entity matches.
    """
    logger.debug(f"Lookup `{dao.entity_cls.__name__}` object with values {kwargs}")

    results = dao.query.filter(**kwargs).all()

    if not results:
        raise ObjectNotFoundError(
            f"`{dao.entity_cls.__name__}` object with values {list(kwargs.items())} "
            f"does not exist."
        )

    if len(results) > 1:
        raise TooManyObjectsError(
            f"More than one object of `{dao.entity_cls.__name__}` exist "
            f"with values {list(kwargs.items())}",
        )

    result: BaseEntity | None = results.first
    assert result is not None
    return result


def exists(dao: DAO, excludes_: dict[str, Any], **filters: Any) -> bool:
    """Return whether any entity matches ``filters`` and none of ``excludes_``."""
    results = dao.query.filter(**filters).exclude(**excludes_)

    return bool(results)

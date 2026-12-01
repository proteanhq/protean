"""Unit of Work identity-map tracking for aggregates a `DAO` loads.

A Unit of Work holds one instance of each aggregate it loads (ADR-0046).
On the first load of an aggregate in a Unit of Work, `track` syncs the
aggregate's ``_event_position`` from the event store. It then registers the
aggregate in the Unit of Work's identity map. On a second load in the same
Unit of Work, `track` returns the tracked instance in place of the new copy.
Only ``add()`` makes a tracked aggregate's events commit with the Unit of
Work. A `DAO` that works outside the Unit of Work (`DAO.is_standalone`) tracks
nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from protean.core.aggregate import BaseAggregate
from protean.utils import DomainObjects
from protean.utils.globals import current_domain, current_uow
from protean.utils.reflection import id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.infra.dao import DAO


def sync_event_position(entity: BaseEntity) -> None:
    """Set an aggregate's ``_event_position`` to the last position in its stream.

    Expected-version checks on later ``raise_()`` calls then count from the
    store. Leaves a non-aggregate entity unchanged, and an aggregate whose
    stream holds no event.
    """
    if entity.element_type != DomainObjects.AGGREGATE:
        return

    id_f = id_field(entity)
    assert id_f is not None and id_f.field_name is not None
    identifier = getattr(entity, id_f.field_name)
    store = current_domain.event_store
    last_message = store.read_last_message(
        f"{entity.meta_.stream_category}-{identifier}"
    )
    if last_message:
        assert last_message.metadata is not None
        assert last_message.metadata.event_store is not None
        entity._event_position = last_message.metadata.event_store.position


def track(dao: DAO, entity: BaseEntity) -> BaseEntity:
    """Return the instance a load through ``dao`` hands back for ``entity``.

    For an aggregate the active Unit of Work already tracks, returns the
    tracked instance. A second copy of the aggregate in the same transaction
    would count versions and event positions from the store. The store has not
    seen the first copy's pending changes.

    For any other aggregate, syncs its event position and returns it. When
    ``dao`` works inside a Unit of Work, the aggregate is registered there
    first. Returns a non-aggregate entity unchanged.
    """
    if not isinstance(entity, BaseAggregate):
        return entity

    tracked = tracked_instance(dao, entity)
    if tracked is not None:
        return tracked

    sync_event_position(entity)
    if not dao.is_standalone:
        current_uow._add_to_identity_map(entity)
    return entity


def tracked_instance(dao: DAO, entity: BaseEntity) -> BaseAggregate | None:
    """Return the active Unit of Work's tracked instance of ``entity``'s aggregate.

    Returns ``None`` when ``dao`` works outside a Unit of Work, when ``entity``
    is not an aggregate, or when the Unit of Work tracks no instance of it.
    """
    if dao.is_standalone or not isinstance(entity, BaseAggregate):
        return None
    id_f = id_field(entity)
    assert id_f is not None and id_f.field_name is not None
    return current_uow._tracked_instance(type(entity), getattr(entity, id_f.field_name))

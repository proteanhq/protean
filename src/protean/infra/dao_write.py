"""Write operations of the `DAO` service.

The write operations keep these guarantees:

- Optimistic concurrency. A save of a persisted aggregate passes the aggregate's
  current ``_version`` to the adapter's ``update`` as the expected version. The
  adapter raises `ExpectedVersionError` when the stored version differs. Under a
  Unit of Work, the adapter can raise it when the session flushes or commits
  instead. A failed save puts a persisted aggregate's ``_version`` back. A
  failed first save leaves it advanced. When the error comes from a flush or the
  commit, the Unit of Work's rollback puts the version back on a provider that
  undoes the write. ``_next_version`` advances once the write commits: at once
  for a standalone save, and on commit inside a Unit of Work.
- Unit of Work. Inside a Unit of Work, a write commits when the Unit of Work
  does, unless the write runs through the `DAO` that `DAO.outside_uow` returns.
  While a Unit of Work is active, a saved or created aggregate enters its
  identity map as saved, unless the write runs through that standalone `DAO`.
  A pending ``Auto(increment=True)`` key is flushed and copied back onto the
  entity before the save returns. When the provider undoes the write, a
  rollback puts back the new, changed and destroyed flags the write set. The
  copied key stays on the entity.
- Pre-persist hooks. The save stamps ``auto_now``, ``auto_now_add`` and
  ``timestamp(on="save")`` fields first, then runs the domain's aggregate
  enrichers. The enrichers skip the framework's internal aggregates.
  ``apply_hooks=False`` skips both. When a
  hook on an aggregate raises or breaks an invariant, the save undoes the
  hook's writes and aborts.
  The ``ValidationError`` names the hook in ``location``, unless the hook
  raised one that already has a ``location``. A projection, or an entity
  saved on its own, gets no undo and no ``location``.
- No save inside ``atomic_change``. A save of an aggregate, or of one of its
  entities, inside an open ``atomic_change`` block raises
  ``IncorrectUsageError`` before any hook runs or any row is written.
- Uniqueness. A create, through ``create`` or a ``save`` of a new entity,
  checks every unique field that holds a value. It skips a field that is
  ``None`` or empty. A ``save`` of a persisted entity checks none. A
  ``save_if_absent`` of a persisted entity checks the keys of the unique
  indexes. The deprecated ``update`` checks the unique fields and leaves
  out the entity's own identifier.
"""

from __future__ import annotations

import datetime
import logging
import operator
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import reduce
from typing import TYPE_CHECKING, Any, cast, get_args

from protean.core.aggregate import (
    BaseAggregate,
    _pre_persist_change,
    _reject_save_inside_atomic_change,
)
from protean.core.database_model import (
    loads_empty_as_none,
    value_object_to_columns,
)
from protean.core.entity import filling_on_save
from protean.core.index import Index
from protean.core.value_object import BaseValueObject
from protean.exceptions import ObjectNotFoundError, ValidationError
from protean.fields.resolved import json_form
from protean.fields.spec import time_role_fields
from protean.port.dao import InsertIfAbsentPort
from protean.port.database import DatabaseCapabilities, DatabaseModelPort
from protean.utils import DomainObjects, _callable_qualname
from protean.utils.globals import _domain_now, current_domain, current_uow
from protean.utils.query import Q
from protean.utils.reflection import (
    declared_fields,
    fields,
    id_field,
    unique_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.fields.base import Field
    from protean.infra.dao import DAO

# The write path logs under the service's logger name.
logger = logging.getLogger("protean.infra.dao")


def _lifecycle_timestamp_fields(
    entity_obj: Any, *, is_create: bool
) -> dict[str, Field]:
    return {
        name: field_obj
        for name, field_obj in fields(entity_obj).items()
        if getattr(field_obj, "auto_now", False)
        or (is_create and getattr(field_obj, "auto_now_add", False))
    }


def _stamp_lifecycle_timestamps(
    entity_obj: Any, to_stamp: dict[str, Field], now: datetime.datetime
) -> None:
    """Set each DateTime/Date field in ``to_stamp`` to ``now``."""
    for name, field_obj in to_stamp.items():
        # An ``auto_now`` field is optional, so ``_python_type`` can be an ``Optional``.
        base_type: Any = getattr(field_obj, "_python_type", None)
        base_type = next(
            (a for a in get_args(base_type) if a is not type(None)), base_type
        )
        value: datetime.date | datetime.datetime = (
            now.date() if base_type is datetime.date else now
        )
        # ``auto_now`` cannot be frozen, so a frozen field here is an
        # ``auto_now_add`` field taking its first stored value.
        with filling_on_save(entity_obj, name):
            setattr(entity_obj, name, value)


@contextmanager
def _pre_persist_hook(
    entity_obj: Any, location: str, *, writes_only_to_self: bool = False
) -> Iterator[None]:
    """Run one pre-persist hook's writes on ``entity_obj``.

    When the object belongs to an aggregate, the writes run in a
    ``_pre_persist_change`` block on the aggregate root. A projection, or an
    entity saved on its own, has no aggregate to check, so its writes run as
    they are.
    """
    root = getattr(entity_obj, "_root", None) or entity_obj
    if not isinstance(root, BaseAggregate):
        yield
        return

    writes_only = entity_obj if writes_only_to_self else None
    with _pre_persist_change(
        root,
        location,
        writes_only=writes_only,
    ):
        yield


def _unique_key_indexes(entity_cls: type[BaseEntity | BaseProjection]) -> list[Index]:
    """Return the unique ``Index`` declarations of ``entity_cls`` with no ``where``.

    Their fields make up the entity's unique keys.
    """
    return [
        index
        for index in getattr(entity_cls.meta_, "indexes", ()) or ()
        if isinstance(index, Index) and index.unique and index.where is None
    ]


def _stored_value(
    database_model_cls: type[DatabaseModelPort], model_obj: Any, name: str
) -> Any:
    # ``_get_value`` is not a ``DatabaseModelPort`` member, but every
    # ``BaseDatabaseModel`` has it and adapters override it for dict records.
    get_value = getattr(database_model_cls, "_get_value", None)
    if get_value is not None:
        return get_value(model_obj, name)
    return getattr(model_obj, name)


def _key_values(
    entity_cls: type[BaseEntity | BaseProjection],
    database_model_cls: type[DatabaseModelPort],
    model_obj: Any,
    index: Index,
) -> dict[str, Any] | None:
    """Return ``model_obj``'s values for ``index``'s fields, keyed by stored name.

    Returns ``None`` when any value is ``None``.
    """
    entity_fields = fields(entity_cls)
    values = {}
    for name in index.fields:
        field_obj = entity_fields.get(name)
        # An index names either a field or the attribute it is stored under,
        # and a filter matches stored names.
        stored_name = getattr(field_obj, "attribute_name", None) or name
        values[stored_name] = _stored_value(database_model_cls, model_obj, stored_name)
    if any(value is None for value in values.values()):
        return None
    return values


def _unique_key_criteria(
    entity_cls: type[BaseEntity | BaseProjection],
    database_model_cls: type[DatabaseModelPort],
    model_obj: Any,
) -> Q | None:
    """Return criteria matching other rows that share a unique key with ``model_obj``.

    A unique key is the values of the fields of one unique index with no
    ``where`` predicate. A key with a ``None`` value is left out, and the result
    is ``None`` when no key is left. The row stored under ``model_obj``'s own
    identifier never matches.
    """
    groups = [
        Q(**values)
        for index in _unique_key_indexes(entity_cls)
        if (values := _key_values(entity_cls, database_model_cls, model_obj, index))
        is not None
    ]
    if not groups:
        return None

    criteria = reduce(operator.or_, groups)
    id_f = id_field(entity_cls)
    assert id_f is not None and id_f.field_name is not None
    id_attr = id_f.attribute_name or id_f.field_name
    identifier = _stored_value(database_model_cls, model_obj, id_attr)
    return criteria & ~Q(**{id_attr: identifier})


def _log_save_failure(exc: Exception) -> None:
    location = getattr(exc, "location", None)
    logger.error(
        f"Failed saving entity because {exc}"
        + (f" (at {location})" if location else "")
    )


class _UniqueKeyTaken(Exception):
    """Raised when an ``InsertIfAbsentPort`` write finds a unique key taken."""


def _is_pending_auto_field(entity_obj: Any, field_name: str, field_obj: Any) -> bool:
    return getattr(field_obj, "increment", False) and (
        getattr(entity_obj, field_name) is None
    )


def _has_pending_auto_field(entity_obj: Any) -> bool:
    return any(
        _is_pending_auto_field(entity_obj, field_name, field_obj)
        for field_name, field_obj in declared_fields(entity_obj).items()
    )


def _reflect_auto_fields(entity_obj: Any, model_obj: Any) -> None:
    """Copy store-generated ``Auto(increment=True)`` values onto ``entity_obj``.

    The store produces such a value during the create. The copy gives the
    caller the persisted identity. Only fields still unset on the entity change,
    so a caller-supplied value is never overwritten.
    """
    for field_name, field_obj in declared_fields(entity_obj).items():
        if _is_pending_auto_field(entity_obj, field_name, field_obj):
            # The generated value sits under the attribute name, which differs
            # from the field name when ``referenced_as`` is set. The memory
            # adapter's model is a dict. An object model (SQLAlchemy) exposes
            # the value as an attribute.
            attribute_name = field_obj.attribute_name
            assert attribute_name is not None
            if isinstance(model_obj, dict):
                field_val = model_obj[attribute_name]
            else:
                field_val = getattr(model_obj, attribute_name)

            with filling_on_save(entity_obj, field_name):
                setattr(entity_obj, field_name, field_val)


def create(dao: DAO, /, *args: Any, **kwargs: Any) -> BaseEntity:
    """Build an entity from the arguments, check its unique fields and insert it."""
    logger.debug(f"Creating new `{dao.entity_cls.__name__}` object using data {kwargs}")

    try:
        entity_obj = dao.entity_cls(*args, **kwargs)

        _record_state(dao, entity_obj)
        _write_insert(dao, entity_obj, if_absent=False)

        entity_obj.state_.mark_saved()

        # The Unit of Work tracks an aggregate written on the Unit of Work's
        # session, so its commit can persist the events the aggregate raised.
        if not dao.is_standalone and entity_obj.element_type == DomainObjects.AGGREGATE:
            current_uow._add_to_identity_map(entity_obj, saved=True)

        # The public return type names entities only. A DAO over a projection
        # returns a projection here.
        return cast("BaseEntity", entity_obj)
    except ValidationError as exc:
        logger.error(f"Failed creating entity because of {exc}")
        raise


def _validate_and_update_version(entity_obj: Any) -> int | None:
    """Advance ``_version`` and return the version the adapter's ``update()`` expects.

    The store must match the expected version atomically in that call. The
    expected version is ``None`` for an entity that is not persisted.
    """
    expected_version: int | None = None

    if entity_obj.state_.is_persisted:
        expected_version = entity_obj._version

    # The model built from this entity carries the new version into the write.
    # ``_next_version`` advances only after the write commits, in ``_save`` or in
    # ``UnitOfWork.commit``.
    entity_obj._version = entity_obj._next_version

    return expected_version


def apply_pre_persist_hooks(dao: DAO, entity_obj: Any) -> None:
    """Stamp timestamp fields, then run aggregate enrichers.

    `DAO.apply_pre_persist_hooks` states the contract.
    """
    is_create = not entity_obj.state_.is_persisted
    stamped = _lifecycle_timestamp_fields(entity_obj, is_create=is_create)
    refreshed = time_role_fields(type(entity_obj), "save")
    if stamped or refreshed:
        steps = []
        if stamped:
            steps.append(f"auto_now stamping of {', '.join(stamped)}")
        if refreshed:
            steps.append(f"timestamp refresh of {', '.join(refreshed)}")
        location = f"{' and '.join(steps)} on {type(entity_obj).__qualname__}"
        # The fields share one clock reading, so a test that freezes the clock
        # controls every value.
        now = _domain_now()
        with _pre_persist_hook(entity_obj, location, writes_only_to_self=True):
            _stamp_lifecycle_timestamps(entity_obj, stamped, now)
            for name in refreshed:
                setattr(entity_obj, name, now)
    if (
        entity_obj.element_type == DomainObjects.AGGREGATE
        and current_domain
        and current_domain._aggregate_enrichers
        and not current_domain._domain_registry.is_internal(dao.entity_cls)
    ):
        for enricher in current_domain._aggregate_enrichers:
            location = (
                f"aggregate enricher {_callable_qualname(enricher)} "
                f"on {type(entity_obj).__qualname__}"
            )
            with _pre_persist_hook(entity_obj, location):
                enricher(entity_obj)


def save(dao: DAO, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
    """Persist ``entity_obj`` as `DAO.save` states."""
    return _save(dao, entity_obj, apply_hooks=apply_hooks, if_absent=False)


def _record_state(dao: DAO, entity_obj: Any) -> None:
    """Let the Unit of Work keep the flags of ``entity_obj`` before a write changes them."""
    if not dao.is_standalone:
        current_uow._state_undo.record_flags(dao.provider.name, entity_obj)


def _save(dao: DAO, entity_obj: Any, *, apply_hooks: bool, if_absent: bool) -> Any:
    """Persist ``entity_obj`` as `DAO.save` states.

    With ``if_absent``, the adapter's ``InsertIfAbsentPort`` members write the
    row.

    Raises:
        IncorrectUsageError: The entity's aggregate is inside an open
            ``atomic_change`` block.
        _UniqueKeyTaken: With ``if_absent``, another row holds a unique key of
            the entity.
    """
    # Reject before the version advances and before any hook writes.
    _reject_save_inside_atomic_change(entity_obj)
    logger.debug(f"Saving `{dao.entity_cls.__name__}` object")
    _record_state(dao, entity_obj)

    expected_version: int | None = None
    if entity_obj.element_type == DomainObjects.AGGREGATE:
        expected_version = _validate_and_update_version(entity_obj)

    try:
        # The hooks run before ``from_entity`` copies the entity into a model.
        # Both kinds run on create and on update. Stamps run before enrichers,
        # so an enricher may override a stamped timestamp. A raising enricher
        # aborts the save, and the ``except`` below rolls back an update's
        # version advance. The call goes through the DAO method, so a patch of
        # `DAO.apply_pre_persist_hooks` applies here.
        if apply_hooks:
            dao.apply_pre_persist_hooks(entity_obj)
            # A hook's change is undone with the write, so record it before
            # ``mark_saved`` clears it.
            _record_state(dao, entity_obj)

        if entity_obj.state_.is_persisted:
            _write_update(dao, entity_obj, expected_version, if_absent)
        else:
            _write_insert(dao, entity_obj, if_absent)

        _mark_written(dao, entity_obj)
        return entity_obj
    except Exception as exc:
        # Roll back the version advance so the entity stays consistent
        # with the persistence store after a failed save.
        if expected_version is not None:
            entity_obj._version = expected_version
        # ``save_if_absent`` logs a ``ValidationError`` only when it
        # re-raises it, because a taken unique key turns it into ``None``.
        if not isinstance(exc, _UniqueKeyTaken) and not (
            if_absent and isinstance(exc, ValidationError)
        ):
            _log_save_failure(exc)
        raise


def _mark_written(dao: DAO, entity_obj: Any) -> None:
    """Mark ``entity_obj`` saved once its row is written."""
    entity_obj.state_.mark_saved()

    # A standalone write is already committed, so match what a reload
    # would give. Under a UoW the commit advances ``_next_version``
    # instead: until then, events raised on this instance belong to
    # the version this transaction writes.
    if dao.is_standalone and entity_obj.element_type == DomainObjects.AGGREGATE:
        entity_obj._next_version = entity_obj._version + 1

    # The Unit of Work tracks an aggregate written on the Unit of Work's
    # session, so its commit can persist the events the aggregate raised.
    if not dao.is_standalone and entity_obj.element_type == DomainObjects.AGGREGATE:
        # The aggregate may have changed since it was loaded, so the Unit of
        # Work keeps this latest copy.
        current_uow._add_to_identity_map(entity_obj, saved=True)


def _write_insert(dao: DAO, entity_obj: Any, if_absent: bool) -> None:
    """Check ``entity_obj``'s unique fields, insert it and copy generated keys onto it.

    Raises:
        ValidationError: A unique field's value is taken.
        _UniqueKeyTaken: With ``if_absent``, another row holds a unique
            key of the entity.
    """
    _validate_unique(dao, entity_obj)

    model_obj = dao.database_model_cls.from_entity(entity_obj)
    with dao._write_scope() as session:
        if if_absent:
            adapter = cast(InsertIfAbsentPort, dao._adapter)
            if not adapter.insert_if_absent(session, model_obj):
                raise _UniqueKeyTaken
        else:
            model_obj = dao._adapter.insert(session, model_obj)

        # A relational adapter assigns an ``Auto(increment=True)`` key only when
        # the INSERT is flushed. Under a Unit of Work, the flush would wait for the
        # commit, after ``add()`` returns. This code flushes here instead. A
        # standalone session flushes when its scope ends. The code skips the
        # flush when no auto field is pending, as with a client-supplied identifier.
        if not dao.is_standalone and _has_pending_auto_field(entity_obj):
            dao.provider._flush_early(session)

    _reflect_auto_fields(entity_obj, model_obj)


def _write_update(
    dao: DAO, entity_obj: Any, expected_version: int | None, if_absent: bool
) -> None:
    """Write ``entity_obj``'s values to its stored row.

    Raises:
        ValidationError: Another row holds the value of a unique value object
            field.
        ExpectedVersionError: The stored version differs from
            ``expected_version``.
        _UniqueKeyTaken: With ``if_absent``, another row holds a unique
            key of the entity.
    """
    # The database holds no constraint across a value object's columns, so the
    # check runs on every update, unlike the check of a plain unique field.
    _validate_unique_value_objects(dao, entity_obj, _own_identifier(dao, entity_obj))

    model_obj = dao.database_model_cls.from_entity(entity_obj)
    with dao._write_scope() as session:
        if not if_absent:
            dao._adapter.update(session, model_obj, expected_version=expected_version)
            return

        adapter = cast(InsertIfAbsentPort, dao._adapter)
        if not adapter.update_if_absent(
            session, model_obj, expected_version=expected_version
        ):
            raise _UniqueKeyTaken


def save_if_absent(dao: DAO, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
    """Save ``entity_obj`` unless another row already holds its unique key.

    `DAO.save_if_absent` states the contract.
    """
    # Reject before the unique-key lookup, which can return ``None`` first.
    _reject_save_inside_atomic_change(entity_obj)
    # The call goes through the DAO method, so a patch of
    # `DAO._save_if_key_free` applies here.
    if DatabaseCapabilities.INSERT_IF_ABSENT not in dao.provider.capabilities:
        return dao._save_if_key_free(entity_obj, apply_hooks=apply_hooks)

    version = (
        entity_obj._version
        if entity_obj.element_type == DomainObjects.AGGREGATE
        else None
    )
    with dao._adapter.claim_lock():
        try:
            return _save(dao, entity_obj, apply_hooks=apply_hooks, if_absent=True)
        except _UniqueKeyTaken:
            pass
        except ValidationError as exc:
            if not _unique_key_taken(dao, entity_obj):
                _log_save_failure(exc)
                raise
        # ``_save`` raises before it marks the entity saved or tracks it
        # in the Unit of Work, so only the version advance is left to undo.
        if version is not None:
            entity_obj._version = version
        return None


def _save_all_if_absent(dao: DAO, aggregates: Sequence[Any]) -> None:
    """Save each aggregate in ``aggregates`` unless another row holds its unique key.

    `DAO._save_all_if_absent` states the contract.
    """
    if _can_write_in_one_savepoint(dao, aggregates):
        with dao._adapter.claim_lock():
            written = _insert_all(dao, aggregates)
        if written:
            return
    # The call goes through the DAO method, so a patch of
    # `DAO.save_if_absent` applies here.
    for aggregate in aggregates:
        dao.save_if_absent(aggregate, apply_hooks=False)


def _can_write_in_one_savepoint(dao: DAO, aggregates: Sequence[Any]) -> bool:
    # One row costs the same savepoint either way, and the row-by-row path
    # needs no rollback before it can skip a taken key.
    return (
        len(aggregates) > 1
        and DatabaseCapabilities.INSERT_IF_ABSENT in dao.provider.capabilities
        and _overrides_insert_all(dao._adapter)
    )


def _overrides_insert_all(adapter: Any) -> bool:
    # An adapter that keeps the port's default writes nothing in one
    # savepoint, so preparing a batch for it would only repeat each row's work.
    return (
        getattr(type(adapter), "_insert_all_in_savepoint", None)
        is not InsertIfAbsentPort._insert_all_in_savepoint
    )


def _insert_all(dao: DAO, aggregates: Sequence[Any]) -> bool:
    """Insert ``aggregates`` in one savepoint and mark each saved.

    Returns ``False`` when nothing was written. Each aggregate then has the
    ``_version`` it had before the call.
    """
    for aggregate in aggregates:
        _reject_save_inside_atomic_change(aggregate)
    # Read every version before any advance, so an aggregate listed twice
    # gets back the version it had before the call.
    versions = [aggregate._version for aggregate in aggregates]
    for aggregate in aggregates:
        _record_state(dao, aggregate)
        _validate_and_update_version(aggregate)
    try:
        models = _write_all(dao, aggregates)
    except Exception as exc:
        _restore_versions(aggregates, versions)
        _log_save_failure(exc)
        raise
    if models is None:
        _restore_versions(aggregates, versions)
        return False

    for aggregate, model_obj in zip(aggregates, models, strict=True):
        _reflect_auto_fields(aggregate, model_obj)
        _mark_written(dao, aggregate)
    return True


def _write_all(dao: DAO, aggregates: Sequence[Any]) -> list[Any] | None:
    """Return the models of ``aggregates`` once written, or ``None`` when nothing was."""
    try:
        for aggregate in aggregates:
            _validate_unique(dao, aggregate)
    except ValidationError:
        # ``save_if_absent`` tells a taken key from a real error, row by row.
        return None
    models = [dao.database_model_cls.from_entity(a) for a in aggregates]
    with dao._write_scope() as session:
        adapter = cast(InsertIfAbsentPort, dao._adapter)
        written = adapter._insert_all_in_savepoint(session, models)
    return models if written else None


def _restore_versions(aggregates: Sequence[Any], versions: list[int]) -> None:
    for aggregate, version in zip(aggregates, versions, strict=True):
        aggregate._version = version


def _save_if_key_free(dao: DAO, entity_obj: Any, *, apply_hooks: bool) -> Any:
    if _unique_key_taken(dao, entity_obj):
        return None
    return dao.save(entity_obj, apply_hooks=apply_hooks)


def _unique_key_taken(dao: DAO, entity_obj: Any) -> bool:
    # The criteria use the values as the store holds them. The model from
    # ``from_entity`` applies a ``Reference``'s identifier, a serialized
    # ``Custom`` field, stored names and any transform a custom database model adds.
    criteria = _unique_key_criteria(
        dao.entity_cls,
        dao.database_model_cls,
        dao.database_model_cls.from_entity(entity_obj),
    )
    return criteria is not None and dao.count(criteria) > 0


def _apply_update(
    dao: DAO,
    /,
    entity_obj: Any,
    *data: Any,
    apply_hooks: bool = True,
    **kwargs: Any,
) -> BaseEntity:
    """Apply a field patch to a persisted entity and save it, as `DAO.update` states."""
    logger.debug(
        f"Updating existing `{dao.entity_cls.__name__}` object with id {entity_obj.id}"
    )

    _reject_save_inside_atomic_change(entity_obj)

    if not entity_obj.state_.is_persisted:
        raise ObjectNotFoundError(
            f"`{dao.entity_cls.__name__}` object with identifier {entity_obj.id} "
            f"does not exist."
        )

    entity_obj._update_data(*data, **kwargs)
    # ``save`` checks no unique field on an update, so the check runs here first.
    _validate_unique(dao, entity_obj, create=False)
    updated: BaseEntity = dao.save(entity_obj, apply_hooks=apply_hooks)
    return updated


def _validate_unique(dao: DAO, entity_obj: Any, create: bool = True) -> None:
    """Check that no stored row holds a unique field value of ``entity_obj``.

    Skips a field that is ``None`` or empty. With ``create`` set to ``False``,
    the identifier fields are not checked, and rows with the entity's own
    identifier are left out of the check. A unique value object field matches
    a row only when every one of its stored columns matches.

    Raises:
        ValidationError: A stored row holds the value of a unique field.
    """
    filters: dict[str, Any] = {}
    excludes: dict[str, Any] = {}

    # ``unique_fields()`` is keyed by stored attribute name, which differs from
    # the field name under ``referenced_as``. The entity, ``exists()`` and
    # ``declared_fields()`` all take the field name.
    for field_obj in unique_fields(dao.entity_cls).values():
        field_name = field_obj.field_name
        assert field_name is not None
        lookup_value = getattr(entity_obj, field_name, None)

        if lookup_value in (None, "", [], (), {}):
            continue

        if not create and field_obj.identifier:
            excludes[field_name] = lookup_value
            continue

        filters[field_name] = lookup_value

    for filter_key, lookup_value in filters.items():
        if dao.exists(excludes, **{filter_key: lookup_value}):
            field_obj = declared_fields(dao.entity_cls)[filter_key]
            field_obj.fail(
                "unique",
                entity_name=dao.entity_cls.__name__,
                field_name=filter_key,
                value=lookup_value,
            )

    _validate_unique_value_objects(dao, entity_obj, excludes)


def _validate_unique_value_objects(
    dao: DAO, entity_obj: Any, excludes: dict[str, Any]
) -> None:
    """Check that no stored row holds the value of a unique value object field.

    ``excludes`` names the rows left out of the check. A value object whose
    columns are all ``None`` is not checked when it loads as ``None``.

    Raises:
        ValidationError: Keyed by the value object field's name.
    """
    for field_name, field_obj in value_object_fields(dao.entity_cls).items():
        value = getattr(entity_obj, field_name, None)
        if not field_obj.unique or value is None:
            continue
        columns = value_object_to_columns(field_obj, value)
        if loads_empty_as_none(field_obj) and all(
            column_value is None for column_value in columns.values()
        ):
            continue
        if _value_object_is_stored(dao, field_name, value, columns, excludes):
            field_obj.fail(
                "unique",
                entity_name=dao.entity_cls.__name__,
                field_name=field_name,
                value=value,
            )


# The forms of a column value that a database cannot compare as a plain value.
_STRUCTURED = (dict, list, tuple, set, frozenset, BaseValueObject)


def _value_object_is_stored(
    dao: DAO,
    field_name: str,
    value: Any,
    columns: dict[str, Any],
    excludes: dict[str, Any],
) -> bool:
    """Return whether a row outside ``excludes`` loads ``value`` under ``field_name``."""
    # A database compares a column that holds a dict, a list or a nested value
    # object by its stored bytes or refuses to compare it, and a JSON ``null``
    # is not SQL ``NULL``. Only plain values filter in the database, and the
    # loaded value object's JSON form decides the match. Value object equality
    # would reject a subclass of the declared class, which loads as that class.
    filters = {
        column: column_value
        for column, column_value in columns.items()
        if column_value is not None and not isinstance(column_value, _STRUCTURED)
    }
    if len(filters) == len(columns):
        return dao.exists(excludes, **filters)
    candidates = dao.query.filter(**filters).exclude(**excludes).limit(None).all()
    expected = json_form(value)
    return any(json_form(getattr(row, field_name)) == expected for row in candidates)


def _own_identifier(dao: DAO, entity_obj: Any) -> dict[str, Any]:
    """Return a filter that matches the row stored under ``entity_obj``'s identifier."""
    id_f = id_field(dao.entity_cls)
    assert id_f is not None and id_f.field_name is not None
    return {id_f.field_name: getattr(entity_obj, id_f.field_name)}


def delete(dao: DAO, entity_obj: Any) -> Any:
    """Delete ``entity_obj``'s row and mark it destroyed, unless it already is."""
    try:
        if not entity_obj.state_.is_destroyed:
            _record_state(dao, entity_obj)
            model_obj = dao.database_model_cls.from_entity(entity_obj)
            with dao._write_scope() as session:
                dao._adapter.delete(session, model_obj)

            entity_obj.state_.mark_destroyed()

        return entity_obj
    except Exception as exc:
        logger.error(f"Failed entity deletion because of {exc}")
        raise


def delete_all(dao: DAO, criteria: Q | None = None) -> int:
    """Delete every row that matches ``criteria``, or every row when it is ``None``.

    Returns the number of rows deleted.
    """
    try:
        with dao._write_scope() as session:
            return dao._adapter.delete_all(session, criteria)
    except Exception as exc:
        logger.error(f"Failed deletion of all records because of {exc}")
        raise

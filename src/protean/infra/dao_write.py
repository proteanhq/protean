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
  When the provider undoes the write, a rollback puts back the new, changed
  and destroyed flags the write set.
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
  out the entity's own identifier. Every save checks each unique value object
  field, a save of a persisted entity included. A SQL database also holds a
  ``UNIQUE`` digest of the value, which refuses a duplicate that a concurrent
  transaction saved after the check.
"""

from __future__ import annotations

import datetime
import json
import logging
import operator
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import Decimal
from functools import reduce
from types import NoneType, UnionType
from typing import TYPE_CHECKING, Annotated, Any, Union, cast, get_args, get_origin

from protean.core.aggregate import (
    BaseAggregate,
    _pre_persist_change,
    _reject_save_inside_atomic_change,
)
from protean.core.database_model import (
    digest_column_name,
    skips_unique_check,
    unique_value_object_fields,
    value_object_digest,
    value_object_to_columns,
)
from protean.core.entity import filling_on_save
from protean.core.index import Index
from protean.core.value_object import BaseValueObject
from protean.exceptions import (
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields.canonical_json import canonical_json
from protean.fields.embedded import embedded_value_object_cls, stored_columns
from protean.fields.resolved import json_form
from protean.fields.spec import time_role_fields
from protean.fields.unique_value import (
    refuse_non_finite,
    refusing_non_finite,
    serialized,
    unique_digest,
    unique_form,
    unique_text,
)
from protean.infra.name_translation import query_names
from protean.port.dao import InsertIfAbsentPort
from protean.port.database import DatabaseCapabilities, DatabaseModelPort
from protean.utils import DomainObjects, _callable_qualname
from protean.utils.from_dict import build_from_dict
from protean.utils.globals import _domain_now, current_domain, current_uow
from protean.utils.query import Q
from protean.utils.reflection import (
    _FIELDS,
    fields,
    id_field,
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
    database_model_cls: type[DatabaseModelPort], model_obj: Any, index: Index
) -> dict[str, Any] | None:
    """Return ``model_obj``'s values for ``index``'s fields, keyed by domain name.

    Returns ``None`` when any value is ``None``.
    """
    names = query_names(database_model_cls)
    values = {
        name: _stored_value(database_model_cls, model_obj, names.stored_name(name))
        for name in index.fields
    }
    if any(value is None for value in values.values()):
        return None
    return values


def _unique_key_criteria(
    entity_cls: type[BaseEntity | BaseProjection],
    database_model_cls: type[DatabaseModelPort],
    model_obj: Any,
) -> Q | None:
    """Return criteria, keyed by domain name, for other rows that share a unique key with ``model_obj``.

    A unique key is the values of the fields of one unique index with no
    ``where`` predicate. A key with a ``None`` value is left out, and the result
    is ``None`` when no key is left. The row stored under ``model_obj``'s own
    identifier never matches.
    """
    groups = [
        Q(**values)
        for index in _unique_key_indexes(entity_cls)
        if (values := _key_values(database_model_cls, model_obj, index)) is not None
    ]
    if not groups:
        return None

    criteria = reduce(operator.or_, groups)
    id_f = id_field(entity_cls)
    assert id_f is not None and id_f.field_name is not None
    id_stored_name = query_names(database_model_cls).stored_name(id_f.field_name)
    identifier = _stored_value(database_model_cls, model_obj, id_stored_name)
    return criteria & ~Q(**{id_f.field_name: identifier})


def _log_save_failure(exc: Exception) -> None:
    location = getattr(exc, "location", None)
    logger.error(
        f"Failed saving entity because {exc}"
        + (f" (at {location})" if location else "")
    )


class _UniqueKeyTaken(Exception):
    """Raised when an ``InsertIfAbsentPort`` write finds a unique key taken."""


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
    """Let the Unit of Work keep the flags of ``entity_obj`` before a write changes them.

    Raises:
        TransactionError: The Unit of Work started in another domain than
            ``dao``'s. It keeps nothing.
    """
    if not dao.is_standalone:
        current_uow._reject_work_of(dao.domain)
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
    """Check ``entity_obj``'s unique fields and insert it.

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
            dao._adapter.insert(session, model_obj)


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
    # The memory and Elasticsearch adapters hold no digest of the value, so the
    # check runs on every update, unlike the check of a plain unique field. On a
    # SQL database it also turns a duplicate into a ``ValidationError``.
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
        written = _write_all(dao, aggregates)
    except Exception as exc:
        _restore_versions(aggregates, versions)
        _log_save_failure(exc)
        raise
    if not written:
        _restore_versions(aggregates, versions)
        return False

    for aggregate in aggregates:
        _mark_written(dao, aggregate)
    return True


def _write_all(dao: DAO, aggregates: Sequence[Any]) -> bool:
    """Insert the rows of ``aggregates`` in one savepoint, and return whether they were written."""
    try:
        for aggregate in aggregates:
            _validate_unique(dao, aggregate)
    except ValidationError:
        # ``save_if_absent`` tells a taken key from a real error, row by row.
        return False
    models = [dao.database_model_cls.from_entity(a) for a in aggregates]
    with dao._write_scope() as session:
        adapter = cast(InsertIfAbsentPort, dao._adapter)
        return bool(adapter._insert_all_in_savepoint(session, models))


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
    model_obj = dao.database_model_cls.from_entity(entity_obj)
    # The adapter's own check compares values as its unique index does, which
    # can differ from its ``exact`` filter.
    adapter_check = getattr(dao._adapter, "_unique_key_held", None)
    if adapter_check is not None:
        with dao.session_scope() as session:
            held: bool | None = adapter_check(session, model_obj)
        if held is not None:
            return held
    criteria = _unique_key_criteria(dao.entity_cls, dao.database_model_cls, model_obj)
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

    if not dao.is_standalone:
        # Before the values are applied, so a refused update leaves the entity as it was.
        current_uow._reject_work_of(dao.domain)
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
    a row that loads the same value, or on a SQL database a row that stores
    the value's digest.

    Raises:
        ValidationError: A stored row holds the value of a unique field.
    """
    filters: dict[str, Any] = {}
    excludes: dict[str, Any] = {}

    for name in dao.query_names.names.values():
        # A value object is unique as a whole, checked below.
        if name.is_path or not name.field.unique:
            continue
        lookup_value = getattr(entity_obj, name.python_name, None)

        if lookup_value in (None, "", [], (), {}):
            continue

        if not create and name.field.identifier:
            excludes[name.key] = lookup_value
            continue

        filters[name.key] = lookup_value

    for filter_key, lookup_value in filters.items():
        if dao.exists(excludes, **{filter_key: lookup_value}):
            dao.query_names.resolve(filter_key).field.fail(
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
    for field_name, field_obj in unique_value_object_fields(dao.entity_cls).items():
        value = getattr(entity_obj, field_name, None)
        columns = value_object_to_columns(field_obj, value)
        if skips_unique_check(field_obj, value, columns):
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
    """Return whether a row outside ``excludes`` holds ``value`` under ``field_name``.

    A row holds the value when it loads the value, or on a SQL database when it
    stores the value's digest. ``columns`` holds the column values by path, such
    as ``ship__city``.
    """
    # A row written before the digest column existed has no digest, and a column
    # that rounds a value loads another one. Each check finds rows that the
    # other misses.
    return _loads_value_object(
        dao, field_name, value, columns, excludes
    ) or _digest_is_stored(dao, field_name, value, excludes)


def _loads_value_object(
    dao: DAO,
    field_name: str,
    value: Any,
    columns: dict[str, Any],
    excludes: dict[str, Any],
) -> bool:
    field_obj = unique_value_object_fields(dao.entity_cls)[field_name]
    # Databases differ on when two dicts, lists or nested value objects are
    # equal, and some refuse to compare them. A JSON ``null`` is also not SQL
    # ``NULL``. Only plain values filter in the database, and the loaded value
    # object's text decides the match. Value object equality would reject a
    # subclass of the declared class, which loads as that class, and would call
    # ``True`` and ``1`` in a dict equal.
    filters = {
        column: column_value
        for column, column_value in columns.items()
        if column_value is not None and not isinstance(column_value, _STRUCTURED)
    }
    if not _stores_digests(dao):
        # A filter on the text ``10.5`` misses a row that stores ``10.50``. An
        # adapter that stores digests finds that row by its digest.
        for inner in stored_columns(field_obj):
            path = f"{field_name}__{inner}"
            if _is_decimal_text(getattr(value, inner, None), columns[path]):
                filters.pop(path, None)
    if len(filters) == len(columns):
        return dao.exists(excludes, **filters)
    candidates = dao.query.filter(**filters).exclude(**excludes).limit(None).all()
    # A field such as ``Custom(Any)`` loads a ``Decimal`` as text, so a row can
    # also match the value that a load builds from the same columns.
    expected = [_comparable(value), _comparable(_loaded_value(field_obj, columns))]
    return any(_comparable(getattr(row, field_name)) in expected for row in candidates)


def _is_decimal_text(value: Any, stored: Any) -> bool:
    return isinstance(value, Decimal) and isinstance(stored, str)


def _comparable(value: Any) -> Any:
    try:
        return unique_text(value)
    except (TypeError, ValueError):
        # A ``Custom`` type can have no JSON form, and an ``int`` can have too
        # many digits for text. The memory adapter stores both as they are.
        return unique_form(value)


def _digest_is_stored(
    dao: DAO, field_name: str, value: Any, excludes: dict[str, Any]
) -> bool:
    if not _stores_digests(dao):
        return False
    field_obj = unique_value_object_fields(dao.entity_cls)[field_name]
    digest = value_object_digest(field_obj, value)
    adapter = cast(Any, dao._adapter)
    with dao.session_scope() as session:
        held: bool = adapter._unique_digest_held(
            session, field_name, digest, dao._stored_criteria(Q(**excludes))
        )
    return held


def _stores_digests(dao: DAO) -> bool:
    # A private marker, because ``DAOPort`` is public.
    return getattr(type(dao._adapter), "_stores_unique_digests", False)


def unique_digests(dao: DAO, values: Mapping[str, Any]) -> dict[str, str | None]:
    """Return the digest of each unique value object that ``values`` sets, keyed by column name.

    ``values`` is keyed by domain name. The result is empty on an adapter that
    stores no digest.

    Raises:
        IncorrectUsageError: The adapter stores digests, and ``values`` sets only
            some columns of a unique value object field.
        ValidationError: ``values`` sets every column of the field, and one holds
            NaN or infinity, alone or inside a list, a dict or a nested value
            object. The error is keyed by the field's name.
    """
    digests: dict[str, str | None] = {}
    for field_name, field_obj in unique_value_object_fields(dao.entity_cls).items():
        paths = [f"{field_name}__{inner}" for inner in stored_columns(field_obj)]
        given = {path: values[path] for path in paths if path in values}
        missing = [path for path in paths if path not in values]
        if not given:
            continue
        if missing:
            _refuse_partial_value(dao, field_name, missing)
            continue
        digest: str | None = None
        if not skips_unique_check(field_obj, given, given):
            stored = dao.query._stored_form_values(given)
            loaded = _assigned_value_object(field_obj, given, stored)
            refuse_non_finite(field_name, loaded)
            # The stored form of a ``Custom`` column can hold a ``Decimal`` NaN
            # as text.
            refuse_non_finite(field_name, _assigned_values(field_obj, given))
            if _stores_digests(dao):
                with refusing_non_finite(field_name):
                    digest = unique_digest(loaded)
        if _stores_digests(dao):
            digests[digest_column_name(field_name)] = digest
    return digests


def _assigned_values(field_obj: Any, given: Mapping[str, Any]) -> list[Any]:
    """Return the values of ``given``, each with the output of its field's serializer."""
    return [
        serialized(column.field_obj, given[f"{field_obj.field_name}__{inner}"])
        for inner, column in stored_columns(field_obj).items()
    ]


def _refuse_partial_value(dao: DAO, field_name: str, missing: list[str]) -> None:
    """Raise ``IncorrectUsageError`` when the adapter stores a digest of the whole value."""
    if not _stores_digests(dao):
        return
    names = ", ".join(f"`{path}`" for path in missing)
    raise IncorrectUsageError(
        f"`{dao.entity_cls.__name__}.{field_name}` is a unique value object, and "
        f"this call sets some of its columns and leaves out {names}. Set every "
        f"column, or load the record, assign a new value object and save it."
    )


def _assigned_value_object(
    field_obj: Any, given: Mapping[str, Any], stored: Mapping[str, Any]
) -> Any:
    """Return the value object that a load builds from ``stored``, with each ``Decimal`` of ``given`` kept.

    ``stored`` holds the stored form of ``given``. Both are keyed by path.
    """
    # A field such as ``Custom(Any)`` loads a ``Decimal`` as text, and the digest
    # of a save comes from the ``Decimal``.
    try:
        exact = {path: _with_decimals(given[path], stored[path]) for path in stored}
        return _built_value_object(field_obj, _inner_columns(field_obj, exact))
    except Exception:  # noqa: BLE001 - a converter can raise any error
        # A text field refuses a ``Decimal`` and takes its stored text.
        return _loaded_value(field_obj, stored)


def _with_decimals(given: Any, stored: Any) -> Any:
    """Return ``stored``, the stored form of ``given``, with the ``Decimal`` in place of its text."""
    if isinstance(given, Decimal):
        return given if stored == str(given) else stored
    if isinstance(given, BaseValueObject):
        given = {name: getattr(given, name, None) for name in getattr(given, _FIELDS)}
    if isinstance(given, dict) and isinstance(stored, dict):
        return {key: _with_decimals(given.get(key), stored[key]) for key in stored}
    if isinstance(given, (set, frozenset)):
        # The stored form of a set is a list in this order.
        given = sorted(given, key=lambda item: canonical_json(json_form(item)))
    if (
        isinstance(given, (list, tuple))
        and isinstance(stored, list)
        and len(given) == len(stored)
    ):
        return list(map(_with_decimals, given, stored))
    return stored


def _loaded_value(field_obj: Any, stored: Mapping[str, Any]) -> Any:
    """Return the value object that a load builds from ``stored``.

    ``stored`` holds the stored form of every column, keyed by path. When the
    value object refuses the columns, the result is a dict of them.
    """
    columns = _inner_columns(field_obj, stored)
    try:
        return _built_value_object(field_obj, columns)
    except Exception:  # noqa: BLE001 - a converter can raise any error
        # A bulk write stores a value that the field refuses, such as text over
        # ``max_length``.
        return {
            inner: _numbers_from_text(
                _stored_annotation(column.field_obj), columns[inner]
            )
            for inner, column in stored_columns(field_obj).items()
        }


def _inner_columns(field_obj: Any, stored: Mapping[str, Any]) -> dict[str, Any]:
    return {
        inner: _with_text_keys(stored[f"{field_obj.field_name}__{inner}"])
        for inner in stored_columns(field_obj)
    }


def _built_value_object(field_obj: Any, columns: dict[str, Any]) -> Any:
    value_object_cls = embedded_value_object_cls(field_obj)
    assert value_object_cls is not None
    return build_from_dict(value_object_cls, columns, rebuild=True)


def _with_text_keys(value: Any) -> Any:
    """Return ``value`` with each dict key as the text a JSON column stores for it."""
    if isinstance(value, dict):
        return {_text_key(key): _with_text_keys(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_with_text_keys(item) for item in value]
    return value


def _text_key(key: Any) -> Any:
    if isinstance(key, str) or not isinstance(key, (int, float, NoneType)):
        return key
    # JSON writes ``True`` as ``"true"`` and ``None`` as ``"null"``.
    return next(iter(json.loads(json.dumps({key: None}))))


def _numbers_from_text(annotation: Any, value: Any) -> Any:
    """Return ``value`` with number text, such as ``"NaN"``, as a ``float`` or a ``Decimal``.

    ``annotation`` names the one number type, alone or with ``None``. The items
    of a list, set, tuple or dict and the fields of a value object follow the
    same rule. Text under any other annotation, such as ``Decimal | float``,
    stays as it is.
    """
    annotation = _sole_type(annotation)
    if annotation in (float, Decimal):
        return _number_from_text(annotation, value)
    if isinstance(value, dict):
        return _numbers_in_dict(annotation, value)
    if isinstance(value, list):
        return _numbers_in_list(annotation, value)
    return value


def _sole_type(annotation: Any) -> Any:
    """Return ``X`` for ``Annotated[X, ...]`` and ``X | None``, else ``annotation``."""
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return _sole_type(args[0])
    if origin in (Union, UnionType):
        members = [member for member in args if member is not NoneType]
        # A union such as ``Decimal | str`` can hold the text itself.
        if len(members) == 1:
            return _sole_type(members[0])
    return annotation


def _numbers_in_dict(annotation: Any, value: dict[Any, Any]) -> dict[Any, Any]:
    fields = getattr(annotation, _FIELDS, None)
    if fields is not None:
        return {
            name: _numbers_from_text(_stored_annotation(fields.get(name)), item)
            for name, item in value.items()
        }
    args = get_args(annotation)
    if get_origin(annotation) is dict and args:
        return {key: _numbers_from_text(args[1], item) for key, item in value.items()}
    return value


def _numbers_in_list(annotation: Any, value: list[Any]) -> list[Any]:
    origin, args = get_origin(annotation), get_args(annotation)
    if not args or origin not in (list, set, frozenset, tuple):
        return value
    fixed = origin is tuple and args[-1] is not Ellipsis
    item_types = args if fixed else args[:1] * len(value)
    if len(item_types) != len(value):
        return value
    return list(map(_numbers_from_text, item_types, value))


def _stored_annotation(field_obj: Any) -> Any:
    """Return the value object class that ``field_obj`` embeds, or the type a data store holds it in."""
    return embedded_value_object_cls(field_obj) or getattr(
        field_obj, "_stored_type", None
    )


def _number_from_text(number: type[float | Decimal], value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return number(value)
    except (ValueError, ArithmeticError):
        # The text names no number, and the column keeps it or the database
        # refuses it.
        return value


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

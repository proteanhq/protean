"""The entity base class, its factory, and the ``invariant`` decorators."""

import copy
import datetime
import functools
import inspect
import logging
import threading
from collections import defaultdict
from collections.abc import Callable, Container, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from enum import Enum
from itertools import count
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    NamedTuple,
    Self,
    cast,
    dataclass_transform,
    get_origin,
    override,
)
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, PrivateAttr
from pydantic import Field as PydanticField
from pydantic import ValidationError as PydanticValidationError
from pydantic.fields import FieldInfo

from protean.core.index import refuse_unbounded_key_strings, reject_raw_indexes
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields.association import (
    Association,
    _HasMany,
    _HasOne,
    _Reference,
    _ReferenceField,
    check_assigned_type,
    is_linked_now,
    is_linking_child,
    loaded_copies,
)
from protean.fields.base import (
    _Field,
    flatten_field_messages,
    merge_field_messages,
)
from protean.fields.basic import ValueObjectList
from protean.fields.child import (
    build_child_fields,
    child_rule_errors,
    child_rules,
    drop_placeholders,
    frozen_text,
    hide_mixin_annotations,
    same_target,
)
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    check_computed_methods,
    computed_fields,
    refuse_computed_assignment,
)
from protean.fields.embedded import embedded_value_object_cls, is_flattened_name
from protean.fields.resolved import (
    ResolvedField,
    generated_identity_overflow,
    identity_value,
    pydantic_errors_and_codes,
    validation_error_from_pydantic,
)
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    _NoClassValue,
    _split_optional,
    adopt_mixin_declarations,
    deferred_fields,
    field,
    field_text,
    fill_time_roles,
    is_rebuilding,
    refuse_field_call_on_descriptor,
    refuse_init_false,
    refuse_reserved_field_name,
    refuse_time_role_values,
    resolve_fieldspecs,
    time_role_fields,
)
from protean.fields.tempdata import (
    AssociationCache,
    HasManyChanges,
    HasOneChanges,
    rebuild_changes,
    record_row_changes,
    stored_children,
)
from protean.fields.tracked import bind, bind_fields, is_set, is_tracked
from protean.integrations.logging import (
    SECURITY_EVENT_INVARIANT_FAILED,
    log_security_event,
)
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
    _ensure_template_dict,
    _generate_identity,
    _refuse_positional,
    _register_invariants,
    _to_identity_form,
    inflection,
    refuse_id_without_identifier_role,
)
from protean.utils.class_form import (
    CLASS_KEYWORDS,
    STORED_WHOLE,
    check_held,
)
from protean.utils.container import (
    SCHEMA_NAME_MOVED,
    DerivedDefault,
    Element,
    OptionsMixin,
)
from protean.utils.element_metaclass import ElementModelMetaclass
from protean.utils.from_dict import build_from_dict, fill_generated_values
from protean.utils.globals import g
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    _field_value,
    _in_event_sourced_cluster,
    association_fields,
    declared_fields,
    fields,
    reference_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.core.index import Index
    from protean.core.value_object import ValueObject
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# A thread-local stack passes the init context (descriptor kwargs, shadow
# kwargs, owner, root) from ``__init__`` to ``model_post_init`` across the
# Pydantic ``super().__init__()`` call. Pydantic clears ``__dict__`` during
# validation and would erase data stored on the instance.
_init_context: threading.local = threading.local()

# The aggregate whose ``@apply`` handler is running, and ``None`` outside every
# handler. ``Aggregate._apply_handler`` sets it on the live path and in
# replay. While it is set, ``refuse_frozen_assignment`` and
# ``refuse_event_sourced_assignment`` let a write through on that aggregate and
# on the entities attached to it. They also let one through on an unattached
# entity of the aggregate's cluster, which covers a child the handler has built
# and not yet added.
applying_aggregate: ContextVar[Any | None] = ContextVar(
    "applying_aggregate", default=None
)


@dataclass
class _ApplyRun:
    """The ``@apply`` handler run in progress, set beside ``applying_aggregate``."""

    # ``headers.time`` of the event the handlers apply, or ``None`` when the
    # event carries no time.
    time: datetime.datetime | None
    # The children whose ``on="save"`` fields this run has set, or that the
    # handler has assigned, keyed by ``id()``. Holding each child keeps its
    # ``id()`` from going to another object during the run.
    stamped: dict[int, Any] = dataclass_field(default_factory=dict)


_apply_run: ContextVar[_ApplyRun | None] = ContextVar("_apply_run", default=None)


@contextmanager
def applying(aggregate: Any, time: datetime.datetime | None) -> Iterator[None]:
    """Mark the ``@apply`` handlers of ``aggregate`` as running for an event raised at ``time``.

    ``applying_aggregate`` and the run's event time get their earlier values
    back when the block exits, also when it raises.
    """
    token = applying_aggregate.set(aggregate)
    run_token = _apply_run.set(_ApplyRun(time))
    try:
        yield
    finally:
        _apply_run.reset(run_token)
        applying_aggregate.reset(token)


def _stamp_mark() -> tuple[_ApplyRun, dict[int, Any]] | None:
    """Return the ``@apply`` run in progress with a copy of its stamped children, or ``None`` outside a run."""
    run = _apply_run.get()
    return None if run is None else (run, dict(run.stamped))


def _rewind_stamps(mark: tuple[_ApplyRun, dict[int, Any]] | None) -> None:
    """Give the run in ``mark`` back the stamped children ``_stamp_mark`` copied.

    A block that restores its children calls it, so a child the block stamped
    takes the event time again on its next assignment.
    """
    if mark is not None:
        run, stamped = mark
        run.stamped.clear()
        run.stamped.update(stamped)


# Descriptor types that bypass Pydantic's ``__setattr__``.
# ``object.__setattr__()`` routes them through the descriptor protocol.
_DESCRIPTOR_TYPES = (
    Association,
    _Reference,
    ValueObjectList,
    _ReferenceField,
)


class _TimeRoleValue(_NoClassValue):
    """Read a time-role field, and refuse a read while it holds no value on an event-sourced aggregate or its entities.

    ``IncorrectUsageError`` keeps ``getattr(order, "placed_at", None)`` and
    ``hasattr`` from hiding the missing value, as ``AttributeError`` would.
    Protean's own copies of the state read ``__dict__`` and never raise.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    @override
    def __get__(self, instance: Any, owner: type | None = None) -> Any:
        if instance is None:
            # Pydantic takes a class attribute that a subclass inherits for
            # the field's default, so the class shows no attribute.
            raise AttributeError(self.name)
        try:
            value = instance.__dict__[self.name]
        except KeyError:
            raise AttributeError(self.name) from None
        if (
            value is None
            # A subclass may declare an inherited time role again as a plain
            # field, and it inherits this descriptor with it.
            and self.name in time_role_fields(type(instance))
            and _in_event_sourced_cluster(type(instance))
        ):
            raise IncorrectUsageError(
                f"`{type(instance).__name__}.{self.name}` holds no value yet. "
                f"An `@apply` method sets the time fields of an event-sourced "
                f"aggregate from its events."
            )
        return value

    def __set__(self, instance: Any, value: Any) -> None:
        instance.__dict__[self.name] = value

    def __delete__(self, instance: Any) -> None:
        try:
            del instance.__dict__[self.name]
        except KeyError:
            raise AttributeError(self.name) from None


class _EntitySnapshot(NamedTuple):
    """The state of one entity, kept to undo a change to it."""

    entity: Any
    values: dict[str, Any]
    # Maps the id of each list, dict or set copied into ``values`` to the field's
    # container it was copied from. ``None`` when ``values`` holds the
    # containers themselves.
    origin: dict[int, Any] | None
    fields_set: set[str]
    root: Any
    owner: Any
    has_joined: bool
    flags: tuple[bool, bool, bool]
    rollbacks: int
    last_save: int
    changed_links: frozenset[str]
    cache: dict[str, Any]
    cache_items: dict[str, list[Any]]
    changes: dict[str, HasManyChanges | HasOneChanges]


def _copy_containers(value: Any, origin: dict[int, Any] | None = None) -> Any:
    """Copy nested lists, dicts and sets, sharing the values inside them.

    A snapshot has to survive in-place changes such as ``tags.append(...)``,
    which a plain ``dict(__dict__)`` copy would share with the live entity.
    With ``origin``, records each copy of a field's list, dict or set against the
    container it was copied from.
    """
    if isinstance(value, list):
        copied: Any = [_copy_containers(item, origin) for item in value]
    elif isinstance(value, dict):
        copied = {key: _copy_containers(item, origin) for key, item in value.items()}
    elif is_set(value):
        copied = set(value)
    else:
        return value
    if origin is not None and is_tracked(value):
        origin[id(copied)] = value
    return copied


def _copy_values(
    entity: Any, values: dict[str, Any], origin: dict[int, Any] | None = None
) -> dict[str, Any]:
    # An association's list in ``__dict__`` is the same object as the one in
    # the fields cache, and ``_restore_entities`` relies on that, so it is not
    # copied here.
    associations = association_fields(entity)
    return {
        name: value if name in associations else _copy_containers(value, origin)
        for name, value in values.items()
    }


def _snapshot_entity(entity: Any, copy_containers: bool = True) -> _EntitySnapshot:
    """Capture what a change can alter on ``entity``.

    Pass ``copy_containers=False`` for a snapshot that undoes one assignment.
    Restoring it puts back the field's old container. It keeps an in-place
    change made to another list, dict or set field of ``entity`` after the snapshot,
    such as one a validator or a ``post`` invariant makes. Copying every container on
    each assignment would slow the assignments of every entity. A snapshot that
    has to outlast arbitrary code, such as an ``atomic_change`` block, needs the
    copies.
    """
    state = entity._state
    cache = state.fields_cache
    origin: dict[int, Any] | None = {} if copy_containers else None
    return _EntitySnapshot(
        entity=entity,
        values=(
            _copy_values(entity, entity.__dict__, origin)
            if copy_containers
            else dict(entity.__dict__)
        ),
        origin=origin,
        fields_set=set(entity.__pydantic_fields_set__),
        root=entity._root,
        owner=entity._owner,
        has_joined=entity._has_joined,
        flags=(state._new, state._changed, state._destroyed),
        rollbacks=state.rollbacks,
        last_save=state.last_save,
        changed_links=state.changed_links,
        cache=dict(cache),
        cache_items={
            name: list(value)
            for name, value in cache.items()
            if isinstance(value, list)
        },
        changes={name: changes.copy() for name, changes in entity._temp_cache.items()},
    )


def _loaded_trees(entities: list[Any]) -> list["Entity"]:
    """Return each entity in ``entities`` and every child loaded below it, each once.

    The first item is ``entities[0]``. The walk reads the fields cache, so it
    never loads from the database.
    """
    seen: dict[int, Any] = {}
    pending = list(reversed(entities))
    while pending:
        entity = pending.pop()
        if not isinstance(entity, Entity) or id(entity) in seen:
            continue
        seen[id(entity)] = entity
        cache = entity._state.fields_cache
        assert isinstance(cache, dict)
        for name in association_fields(entity):
            loaded = cache.get(name)
            pending.extend(loaded if isinstance(loaded, list) else [loaded])
    return list(seen.values())


def _snapshot_entity_trees(entities: list[Any]) -> list[_EntitySnapshot]:
    """Snapshot each entity in ``entities`` and every child loaded below it.

    The first snapshot is for ``entities[0]``. An association change touches
    the owner, the children it adds or removes, and the children of a removed
    child.
    """
    return [_snapshot_entity(entity) for entity in _loaded_trees(entities)]


def _restore_entities(snapshots: list[_EntitySnapshot]) -> None:
    """Put back what ``_snapshot_entity`` captured.

    Writes into the current ``__dict__``, because Pydantic's assignment
    validation replaces the ``__dict__`` object. Copies again on the way back,
    because one snapshot can sit in nested ``atomic_change`` blocks and be
    restored by each. Runs no validation and no invariants.

    An entity that a save wrote, or a Unit of Work rollback put back, after its
    snapshot keeps the flags that say whether its row exists. An entity that a save
    wrote is also marked changed, because the row holds the undone values. The
    trackers then record what the next save has to write for the restored children.
    """
    saved = {id(each.entity) for each in snapshots if _was_saved(each)}
    # The flags and trackers show which rows exist only until the restore.
    outdated = [
        (snapshot.entity, _stored_in_loaded_fields(snapshot))
        for snapshot in snapshots
        if _was_saved(snapshot)
        or _was_rolled_back(snapshot)
        # A save can write a child and leave its unchanged parent out.
        or any(id(child) in saved for child in _children_in(snapshot))
    ]
    for snapshot in snapshots:
        entity = snapshot.entity
        entity.__dict__.clear()
        entity.__dict__.update(_copy_values(entity, snapshot.values))
        # Each list, dict and set of a field takes back the container that held it
        # when the snapshot was taken, so a reference taken before the change
        # follows its own item.
        bind_fields(entity, reuse=snapshot.values, origin=snapshot.origin)
        object.__setattr__(entity, "__pydantic_fields_set__", set(snapshot.fields_set))
        entity._root = snapshot.root
        entity._owner = snapshot.owner
        entity._has_joined = snapshot.has_joined

        _restore_flags(snapshot)
        state = entity._state

        cache = state.fields_cache
        cache.clear()
        cache.update(snapshot.cache)
        for name, items in snapshot.cache_items.items():
            # A child list refuses a slice assignment.
            list.__setitem__(cache[name], slice(None), items)

        entity._temp_cache.clear()
        entity._temp_cache.update(
            {name: changes.copy() for name, changes in snapshot.changes.items()}
        )

    # The flags of every child are back, and the records depend on them.
    for entity, rows in outdated:
        for name, children in rows.items():
            rebuild_changes(entity, name, children)


def _was_rolled_back(snapshot: _EntitySnapshot) -> bool:
    """Return whether a Unit of Work rollback put the entity back after ``snapshot``."""
    rollbacks: int = snapshot.entity._state.rollbacks
    return rollbacks != snapshot.rollbacks


def _was_saved(snapshot: _EntitySnapshot) -> bool:
    """Return whether a save that was not rolled back wrote the entity after ``snapshot``."""
    last_save: int = snapshot.entity._state.last_save
    # A rollback puts back the number of an earlier save, which is not higher.
    return last_save > snapshot.last_save


def _children_in(snapshot: _EntitySnapshot) -> Iterator[Any]:
    """Yield each child entity that the loaded association fields in ``snapshot`` hold."""
    for name in association_fields(snapshot.entity):
        if name in snapshot.cache_items:
            yield from snapshot.cache_items[name]
        elif snapshot.cache.get(name) is not None:
            yield snapshot.cache[name]


def _restore_flags(snapshot: _EntitySnapshot) -> None:
    """Put back the flags in ``snapshot``, unless a save or a rollback has set them since."""
    state = snapshot.entity._state
    was_saved = _was_saved(snapshot)
    if not was_saved and not _was_rolled_back(snapshot):
        state._new, state._changed, state._destroyed = snapshot.flags
        state.changed_links = snapshot.changed_links
    elif (was_saved or snapshot.flags[1]) and not state._changed:
        # The save cleared the flag, and its row holds values that the restore undoes.
        state._mark_changed()


@contextmanager
def _undo_on_failure(snapshots: list[_EntitySnapshot]) -> Iterator[None]:
    """Restore ``snapshots`` when the block raises, then re-raise."""
    try:
        yield
    except BaseException:
        _restore_entities(snapshots)
        raise


class _SuppliedChild(NamedTuple):
    """What a constructor call knew of one supplied child before it changed the child."""

    snapshot: _EntitySnapshot
    # A save that wrote a row after the capture has a higher number.
    save_number: int
    # Whether the ``@apply`` run in progress had already stamped the child.
    stamped: bool


class _SuppliedChildren:
    """The children passed to one constructor call, with what undoes a failed call."""

    def __init__(self) -> None:
        self._captured: dict[int, _SuppliedChild] = {}
        self._newly_joined: list[Entity] = []

    def capture(self, association_values: Mapping[str, Any]) -> None:
        """Keep the state of each child in ``association_values`` and of every child loaded below it.

        A child captured earlier in the call keeps its first state. Pass all the
        values before the first is assigned. An assignment overwrites the links of
        its children, and one child can be in two values.
        """
        children = [
            child
            for value in association_values.values()
            for child in _association_items(value)
        ]
        run = _apply_run.get()
        save_number = next(_save_numbers)
        for entity in _loaded_trees(children):
            if id(entity) not in self._captured:
                self._captured[id(entity)] = _SuppliedChild(
                    _snapshot_entity(entity),
                    save_number,
                    stamped=run is not None and id(entity) in run.stamped,
                )

    def mark_joined(self, aggregate: "Entity") -> None:
        """Mark every loaded child of ``aggregate`` as joined.

        The aggregate becomes the root of its children only after its
        construction ends. The mark makes a child that an invariant or a
        ``model_post_init`` override changes before that point run its own
        invariants.
        """
        for entity in _loaded_trees([aggregate]):
            if entity is not aggregate and not entity._has_joined:
                entity._has_joined = True
                self._newly_joined.append(entity)

    @contextmanager
    def undo_on_failure(self) -> Iterator[None]:
        """Undo the constructor call when the block raises, then re-raise.

        The captured children take back their state, and the children that
        ``mark_joined`` marked lose the mark. A captured child whose
        ``on="save"`` fields were first set in an ``@apply`` handler after its
        capture takes the event time again on its next assignment.
        """
        try:
            yield
        except BaseException:
            for child in self._newly_joined:
                child._has_joined = False
            self._restore_captured()
            self._forget_new_stamps()
            raise

    def _restore_captured(self) -> None:
        """Restore the captured children, and record what the next save has to write.

        A save during the call can store or delete children that the restored
        fields do not agree with.
        """
        captured = list(self._captured.values())
        # The flags and trackers show which rows exist only until the restore.
        rows = [_stored_in_loaded_fields(each.snapshot) for each in captured]
        _restore_entities([_keep_save(each) for each in captured])
        for each, stored in zip(captured, rows, strict=True):
            expected = _stored_in_loaded_fields(each.snapshot)
            for name, children in stored.items():
                record_row_changes(
                    each.snapshot.entity,
                    name,
                    expected[name],
                    children,
                    since=each.save_number,
                )

    def _forget_new_stamps(self) -> None:
        """Drop each captured child from the ``@apply`` run that stamped it after its capture."""
        run = _apply_run.get()
        if run is not None:
            for key, each in self._captured.items():
                if not each.stamped:
                    run.stamped.pop(key, None)


def _keep_save(captured: _SuppliedChild) -> _EntitySnapshot:
    """Return the snapshot of ``captured``, with what a later save or delete of its row fixed.

    An entity that a save wrote is marked stored and changed. The row can hold
    the link to the refused parent, so the next save has to write it again. The
    entity also keeps its identifier, which can be first assigned during the call.
    An entity whose row a save deleted stays marked deleted, and the next save
    of its parent inserts it.
    """
    snapshot = captured.snapshot
    entity = snapshot.entity
    state = entity._state
    if state.last_save > captured.save_number:
        id_name = getattr(type(entity), _ID_FIELD_NAME)
        snapshot = snapshot._replace(
            flags=(False, True, False),
            rollbacks=state.rollbacks,
            last_save=state.last_save,
            values={**snapshot.values, id_name: getattr(entity, id_name)},
            fields_set=snapshot.fields_set | {id_name},
        )
    if state._destroyed:
        return snapshot._replace(
            flags=(False, False, True),
            rollbacks=state.rollbacks,
            last_save=state.last_save,
        )
    return snapshot


def _stored_in_loaded_fields(snapshot: _EntitySnapshot) -> dict[str, dict[Any, Any]]:
    """Return the children stored now under each association field that ``snapshot`` holds loaded."""
    return {
        name: stored_children(snapshot.entity, name)
        for name in association_fields(snapshot.entity)
        if name in snapshot.cache
    }


# The children passed to the constructor call in progress.
_supplied_children: ContextVar[_SuppliedChildren | None] = ContextVar(
    "_supplied_children", default=None
)


class _EntityMetaclass(ElementModelMetaclass):
    """The metaclass of aggregates and entities."""

    # A type checker reads the constructor keywords from the class, and a
    # ``__call__`` it can see would replace them.
    if not TYPE_CHECKING:

        def __call__(cls, *args: Any, **kwargs: Any) -> Any:
            """Build an entity, and restore the children passed to it when the call raises.

            The call includes an ``__init__`` override. A child passed as the
            keyword of its ``_HasOne`` or ``_HasMany`` field takes back the links and
            field values it had before the override ran. A child that the override
            receives under another name takes back those it had when the override
            passed it to ``super().__init__()``. A child saved during the call keeps
            the identifier it was saved with.
            """
            children = _SuppliedChildren()
            children.capture(_split_association_values(cls, kwargs)[1])
            token = _supplied_children.set(children)
            try:
                with children.undo_on_failure():
                    return super().__call__(*args, **kwargs)
            finally:
                _supplied_children.reset(token)


@contextmanager
def _checks_off(target: Any) -> Iterator[None]:
    """Run the block with the invariant checks of ``target`` off.

    Writing a child's link to its parent assigns a field of the child, which
    would check the aggregate halfway through the change.
    """
    previous = target._disable_invariant_checks
    target._disable_invariant_checks = True
    try:
        yield
    finally:
        target._disable_invariant_checks = previous


def _add_missing_snapshots(
    block: list[_EntitySnapshot], snapshots: list[_EntitySnapshot]
) -> None:
    """Add to ``block`` each of ``snapshots`` whose entity ``block`` does not hold yet."""
    known = {id(snapshot.entity) for snapshot in block}
    block.extend(snapshot for snapshot in snapshots if id(snapshot.entity) not in known)


def _add_to_open_writes(target: Any, snapshots: list[_EntitySnapshot]) -> None:
    """Add ``snapshots`` to every write that is collecting changes on ``target``."""
    for write in target._open_writes:
        _add_missing_snapshots(write, snapshots)


# The events an aggregate holds, its ``_version`` and its ``_event_position``.
type _EventMark = tuple[list[Any], int, int]


class _WriteUndo:
    """What undoes one write to ``target`` or to an entity below it.

    Create it before the ``pre`` invariants run. It then also drops the events
    raised during the write, because they can describe the undone changes. It keeps
    them when the aggregate was saved during the write and that save was not rolled
    back before the write failed. A field validator can make such a save, and so can
    a ``post`` invariant that ``DAO.claim()`` runs. An invariant that an assignment or
    a change to a child list runs cannot.
    """

    def __init__(self, target: Any) -> None:
        self._target = target
        self.snapshots: list[_EntitySnapshot] = []
        # With the checks off, no invariant runs that could raise an event. A child
        # that no aggregate holds cannot raise one.
        self._event_mark: _EventMark | None = (
            target._event_mark()
            if target.element_type == DomainObjects.AGGREGATE
            and not target._disable_invariant_checks
            else None
        )
        self._last_save = target._state.last_save

    def add(self, snapshots: list[_EntitySnapshot]) -> None:
        """Add each of ``snapshots`` whose entity has no earlier snapshot here."""
        _add_missing_snapshots(self.snapshots, snapshots)

    @contextmanager
    def collect_changes(self) -> Iterator[None]:
        """Add the state of each entity that a nested write to the target changes.

        A nested write to an entity below the target counts. A write to another
        aggregate does not.

        With the invariant checks of the target off, as in event replay, no
        invariant runs in the block, so it collects nothing.
        """
        if self._target._disable_invariant_checks:
            yield
            return
        self._target._open_writes.append(self.snapshots)
        try:
            yield
        finally:
            self._target._open_writes.pop()

    @contextmanager
    def on_failure(self) -> Iterator[None]:
        """Undo the write when the block raises, then re-raise."""
        try:
            yield
        except BaseException:
            self.undo()
            raise

    def undo(self) -> None:
        """Put back what the write changed, and drop the events raised during it."""
        _restore_entities(self.snapshots)
        mark = self._event_mark
        # A field validator can save the aggregate, and so can a ``post`` invariant
        # that ``DAO.claim()`` runs. The events then belong to that save, and
        # dropping them would leave its row without them. A rollback puts back the
        # number of an earlier save, which is not higher.
        if mark is not None and self._target._state.last_save <= self._last_save:
            self._target._rewind_events(mark)


class _FieldsCacheDescriptor:
    def __get__(
        self, instance: Any, cls: type[Any] | None = None
    ) -> "_FieldsCacheDescriptor | dict[str, Any]":
        if instance is None:
            return self
        res = instance.fields_cache = {}
        return res


# Never goes back, so a save made after a rollback cannot repeat the number of a
# save that the rollback undid.
_save_numbers = count(1)


class _EntityState:
    def __init__(self) -> None:
        self._new = True
        self._changed = False
        self._destroyed = False
        # Set when a save wrote the row of an aggregate with ``fact_events`` and then
        # failed before it raised the fact event. The changed flag cannot carry
        # this, because a rollback keeps that flag as an edit made after the save.
        self.fact_event_due = False
        # The number of the last save that wrote the row and was not rolled back. A
        # repeat save in one Unit of Work leaves the version of an aggregate as it
        # is, so the version cannot show such a save.
        self.last_save = 0
        # How many times a rollback put this state back. A snapshot taken before a
        # rollback holds flags that no longer say whether the row exists.
        self.rollbacks = 0
        # The links to a parent that a child list or a ``_HasOne`` wrote on this object,
        # while nothing else changed it since the last save. Empty after any other
        # change. The save then writes these links and the timestamps it sets
        # alone, because the row can hold newer values of the other fields, saved from
        # another object of the child.
        self.changed_links: frozenset[str] = frozenset()

    @property
    def is_new(self) -> bool:
        return self._new

    @property
    def is_persisted(self) -> bool:
        return not self._new

    @property
    def is_changed(self) -> bool:
        return self._changed

    @property
    def is_destroyed(self) -> bool:
        return self._destroyed

    def _mark_new(self) -> None:
        # A child deleted and then reinserted in one save, such as one moved
        # to another parent, must accept later edits and deletes.
        self._new = True
        self._destroyed = False
        self.changed_links = frozenset()

    def number_save(self) -> None:
        """Give the save that wrote the row a number higher than every earlier save."""
        self.last_save = next(_save_numbers)

    def _mark_saved(self) -> None:
        self._new = False
        self._changed = False
        self.changed_links = frozenset()

    def mark_retrieved(self) -> None:
        """Mark an entity loaded from a store as persisted and unchanged.

        A database adapter calls it for the rows it loads itself.
        """
        self._mark_saved()

    def _mark_changed(self) -> None:
        if not (self._new or self._destroyed):
            self._changed = True
        self.changed_links = frozenset()

    def _mark_destroyed(self) -> None:
        self._destroyed = True
        self._changed = False
        self.changed_links = frozenset()
        self.fact_event_due = False

    def copy(self) -> "_EntityState":
        """Return a copy that later changes to this state do not affect.

        The copy's ``fields_cache`` holds the same child entities.
        """
        other = _EntityState()
        other._new = self._new
        other._changed = self._changed
        other._destroyed = self._destroyed
        other.fact_event_due = self.fact_event_due
        other.last_save = self.last_save
        other.rollbacks = self.rollbacks
        other.changed_links = self.changed_links
        cache = self.fields_cache
        assert isinstance(cache, dict)
        # ``_restore_entities`` writes into a cached list in place, so the copy
        # needs its own list.
        other.fields_cache = {
            name: list(value) if isinstance(value, list) else value
            for name, value in cache.items()
        }
        return other

    fields_cache = _FieldsCacheDescriptor()


# Entities are constructed by keyword only (pydantic's ``__init__`` takes
# ``**data``), so field order does not matter to a type checker.
@dataclass_transform(
    kw_only_default=True,
    field_specifiers=(FieldSpec, field),
)
class Entity(Element, BaseModel, OptionsMixin, metaclass=_EntityMetaclass):
    """Base class for entities, domain objects with a unique identity inside an aggregate.

    Entities are mutable. Two entities are equal when they have the same
    identifier, whatever their other attribute values. Assigning a field
    validates the new value. Once an aggregate holds the entity, the assignment
    also runs the entity's pre and post invariants.

    Fields are declared with Python type annotations and optional ``field()``
    rules. An ``id`` identity field is added unless one is declared
    with ``identifier=True``.

    The ``state_`` property reports whether the entity is new, persisted,
    changed or destroyed. Events an entity raises are recorded on its
    aggregate root. See the entities guide.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other entities. It needs no ``part_of``, and creating an instance raises ``NotSupportedError``. A class statement adds no ``id`` field to it. |
    | ``part_of`` | ``type`` or ``str`` | Required | The aggregate this entity belongs to, or the parent entity for a nested entity, as the class or its name. |
    | ``auto_add_id_field`` | ``bool`` | ``True`` | Whether Protean adds an ``id`` identity field when no field sets ``identifier=True``. |
    | ``indexes`` | ``tuple`` of ``Index`` | ``()`` | Indexes the persistence layer creates for the entity's table. A raw SQL index from ``Index.from_sql`` raises ``IncorrectUsageError``, because it belongs in a database model's ``indexes``. |
    | ``schema_name`` | ``str`` | Class name in snake case | The table or collection name Protean derives and stores on ``meta_``. A database model's ``schema_name`` sets the table name, and passing ``schema_name`` here raises ``ConfigurationError``. |
    | ``limit`` | ``int`` | ``100`` | The number of records a query returns when it sets no limit. ``None`` or a negative value removes the limit. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this entity. |

    An entity takes no ``database`` option. ``domain.init()`` sets
    ``meta_.database`` on a concrete entity to its aggregate's ``database``.

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values.

    Raises:
        TypeError: A positional argument is passed.
    """

    element_type: ClassVar[str] = DomainObjects.ENTITY

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            auto_add_id_field: bool = True,
            indexes: "tuple[Index, ...]" = (),
            part_of: type | str | None = None,
            limit: int | None = 100,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._init_entity_subclass()

    @classmethod
    def _init_entity_subclass(cls) -> None:
        refuse_reserved_field_name(cls)
        cls._invariants = defaultdict(dict)
        setattr(cls, _FIELDS, {})

        check_computed_methods(cls)
        # ``_maybe_inject_auto_id()`` has to see FieldSpec identifiers such as
        # ``id = FieldSpec(str)``, so they resolve first.
        cls._resolve_fieldspecs()

        # Pydantic's ``complete_model_class()`` runs after this hook and builds
        # a model field from the injected ``id`` annotation.
        cls._maybe_inject_auto_id()

    if TYPE_CHECKING:
        # Declared for static checkers only. ``__init_subclass__`` assigns each
        # subclass its own dict, which maps an invariant stage ("pre" or "post")
        # to the methods by name.
        _invariants: ClassVar[defaultdict[str, dict[str, Callable[..., Any]]]]

    # ``validate_default`` passes defaults through the field schema like
    # assigned values, so a default of the wrong type raises at creation.
    model_config = ConfigDict(
        validate_assignment=True,
        validate_default=True,
        extra="forbid",
        ignored_types=(
            _HasOne,
            _HasMany,
            _Reference,
            ValueObjectList,
            FieldSpec,
            _FieldDeclaration,
            computed,
            # A plain class constant such as ``REGEXP = r"..."`` needs no
            # ``ClassVar`` annotation.
            str,
            int,
            float,
            bool,
            list,
            dict,
            tuple,
            set,
            type,
        ),
    )

    _initialized: bool = PrivateAttr(default=False)
    _state: _EntityState = PrivateAttr(default_factory=_EntityState)
    _root: Any = PrivateAttr(default=None)
    _owner: Any = PrivateAttr(default=None)
    # Set True when an aggregate takes this entity. ``_root`` alone cannot tell:
    # it is ``None`` while an aggregate that takes the entity is constructed.
    _has_joined: bool = PrivateAttr(default=False)
    _temp_cache: AssociationCache = PrivateAttr(default_factory=AssociationCache)
    _events: list[Any] = PrivateAttr(default_factory=list)
    _disable_invariant_checks: bool = PrivateAttr(default=False)
    # One snapshot list per open ``atomic_change`` block on this aggregate. An
    # association change inside a block adds the children it links, so the
    # block can undo the link when it fails.
    _atomic_snapshots: list[list["_EntitySnapshot"]] = PrivateAttr(default_factory=list)
    # One snapshot list per open write. A write is open while its ``pre`` and ``post``
    # invariants run. A ``_HasOne`` assignment is open until it returns. An
    # ``atomic_change`` block adds its list while the ``post`` invariants run on its
    # exit, after its status check. Until then the lists stay apart from the blocks,
    # because a block also reads its snapshots as the starting status of each entity.
    _open_writes: list[list["_EntitySnapshot"]] = PrivateAttr(default_factory=list)
    # Set True only for the duration of an ``@apply`` handler during event
    # replay (by ``Aggregate._apply``). While set, ``__setattr__`` drops an
    # assignment to a reserved (removed) field name instead of raising, and
    # ``Aggregate.__getattr__`` turns the list calls that add or remove a child
    # on a reserved name into no-ops.
    _replaying: bool = PrivateAttr(default=False)

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is Entity:
            raise NotSupportedError("Entity cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("aggregate_cluster", None),
        ("auto_add_id_field", True),
        ("indexes", ()),
        ("part_of", None),
        (
            "schema_name",
            DerivedDefault(lambda cls: inflection.underscore(cls.__name__)),
        ),
        ("limit", 100),
        ("suppress_checks", ()),
    ]

    _moved_options: ClassVar[Mapping[str, str]] = SCHEMA_NAME_MOVED

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        """Move annotation-style descriptors into the class namespace, then resolve FieldSpecs.

        Python puts the value of ``field: Descriptor()`` into
        ``__annotations__``. Pydantic and ``__pydantic_init_subclass__`` scan
        ``vars(cls)`` for descriptors, so the method moves them there. It calls
        ``__set_name__`` itself, because ``setattr`` does not call it.

        In the typed-annotation style (``entries: list[Entry] =
        _HasMany(Entry)``), the descriptor is already in ``vars(cls)``. The type
        annotation stays in ``__annotations__``. Pydantic would build a
        required model field from it in place of the descriptor, so the method
        drops the annotation too.
        """
        adopt_mixin_declarations(cls)
        own_annots: dict[str, Any] = inspect.get_annotations(cls)
        namespace = vars(cls)
        to_remove: list[str] = []
        for name, value in list(own_annots.items()):
            if isinstance(value, _DESCRIPTOR_TYPES):
                refuse_field_call_on_descriptor(name, value, namespace.get(name))
                setattr(cls, name, value)
                if hasattr(value, "__set_name__"):
                    value.__set_name__(cls, name)
                to_remove.append(name)
            elif isinstance(namespace.get(name), _DESCRIPTOR_TYPES):
                # The annotation beside an association descriptor gives a type
                # checker the type the descriptor reads as.
                to_remove.append(name)
        if to_remove:
            annots = dict(own_annots)
            for name in to_remove:
                del annots[name]
            cls.__annotations__ = annots

        hide_mixin_annotations(cls)
        resolve_fieldspecs(cls, build_child_fields(cls))

    @classmethod
    def _maybe_inject_auto_id(cls) -> None:
        """Refuse an ``id`` that is not the identifier, and inject ``id`` when the class declares no identifier field.

        It skips the ``Entity`` and ``Aggregate`` base classes. It adds no
        ``id`` to a class whose own class keywords set ``abstract=True`` or
        ``auto_add_id_field=False``.

        Raises:
            IncorrectUsageError: The class declares a field named ``id`` that
                is not its identifier.
        """
        if (cls.__module__, cls.__qualname__) in _ELEMENT_BASES:
            return
        maybe_inject_auto_id(cls)

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        drop_placeholders(cls)

        fields_dict: dict[str, Any] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        for fname in getattr(cls, STORED_WHOLE, ()):
            fields_dict[fname]._stored_whole = True

        for klass in cls.__mro__:
            for name, attr in vars(klass).items():
                if (
                    isinstance(attr, (Association, _Reference, ValueObjectList))
                    and name not in fields_dict
                ):
                    fields_dict[name] = attr
        fields_dict.update(computed_fields(cls))

        setattr(cls, _FIELDS, fields_dict)

        for name in time_role_fields(cls):
            setattr(cls, name, _TimeRoleValue(name))

        if not cls.meta_.abstract:
            cls.__track_id_field()

    @classmethod
    def __track_id_field(cls) -> None:
        id_fields = [
            field
            for _, field in getattr(cls, _FIELDS, {}).items()
            if getattr(field, "identifier", False)
        ]

        if len(id_fields) > 1:
            raise NotSupportedError(
                {
                    "_entity": [
                        (
                            f"Multiple identifier fields found in entity {cls.__name__}. "
                            "Only one identifier field is allowed."
                        )
                    ]
                }
            )
        elif len(id_fields) == 1:
            setattr(cls, _ID_FIELD_NAME, id_fields[0].field_name)

    @staticmethod
    def _get_class_descriptor(klass: type[Any], name: str) -> Any:
        """Look up a descriptor on the class MRO without triggering __get__.

        ``getattr(cls, name)`` invokes the data descriptor protocol, which
        may return ``None`` or ``[]`` for association descriptors.  Scanning
        ``__dict__`` directly returns the raw descriptor object.
        """
        for mro_cls in klass.__mro__:
            if name in vars(mro_cls):
                attr = vars(mro_cls)[name]
                if isinstance(attr, _DESCRIPTOR_TYPES):
                    return attr
        return None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        _refuse_unresolved_part_of(type(self))
        event_sourced = _in_event_sourced_cluster(type(self))
        if not is_rebuilding():
            # A time role with ``init=False`` gets the ``@apply`` message, so
            # this check runs first.
            if event_sourced:
                refuse_time_role_values(type(self), kwargs)
            refuse_init_false(type(self), kwargs)
        if not event_sourced:
            fill_time_roles(type(self), kwargs)
        owner = kwargs.pop("_owner", None)
        root = kwargs.pop("_root", None)
        # ``_version`` is a private attribute. ``kwargs`` accepts it for
        # backward compatibility, as in repository hydration, and
        # ``model_post_init`` sets it after init.
        _version_value = kwargs.pop("_version", None)

        entity_cls = type(self)
        # Pydantic would report a flattened value object key such as
        # ``billing_address_street`` as an extra input. The key is taken out
        # here and reported with a message that names the value object field.
        flattened = _pop_flattened_value_object_keys(entity_cls, kwargs)

        # Pydantic's ``__init__`` rejects ``_Reference`` link fields
        # (``order_id``) under ``extra="forbid"``. ``_write_shadow_values`` sets them.
        # ``_split_init_values`` takes them out of ``kwargs`` before Pydantic
        # init, with the association values.
        values = _split_init_values(
            kwargs,
            _shadow_field_names(entity_cls),
            lambda name: self._get_class_descriptor(entity_cls, name) is not None,
        )
        descriptor_kwargs = values.descriptor_kwargs
        shadow_kwargs = values.shadow_kwargs
        values.kwargs.update(_declared_link_values(entity_cls, descriptor_kwargs))

        collected_errors: dict[str, list[str]] = {}
        collected_codes: list[str] = []

        # ``model_post_init`` runs inside ``super().__init__()`` and reads the
        # descriptor and shadow kwargs from this stack.
        stack: list[dict[str, Any]] = getattr(_init_context, "stack", [])
        depth_before_init = len(stack)
        stack.append(
            {
                "descriptor_kwargs": descriptor_kwargs,
                "shadow_kwargs": shadow_kwargs,
                "failures": flattened,
                "owner": owner,
                "root": root,
                "_version": _version_value,
                "children": _supplied_children.get(),
            }
        )
        _init_context.stack = stack

        try:
            super().__init__(**values.kwargs)
        except PydanticValidationError as e:
            collected_errors, collected_codes = pydantic_errors_and_codes(e, type(self))
            # ``model_post_init`` did not run, so the descriptor fields were
            # never validated. Validate them here so every failing field
            # reports at once.
            _collect_descriptor_errors(
                entity_cls, descriptor_kwargs, collected_errors, collected_codes
            )
            if not _applying_to(self, root):
                _collect_identity_overflow(
                    entity_cls, values.kwargs, collected_errors, collected_codes
                )
            for name, err in flattened:
                _merge_validation_error(collected_errors, collected_codes, name, err)
        finally:
            # ``model_post_init`` pops this call's entry when init succeeds.
            # Init can raise before ``model_post_init`` runs: Pydantic field
            # validation fails, or an abstract class is rejected. The entry then
            # stays on the stack. The snapshot loader catches such errors in a
            # loop when it reloads a stale aggregate, and it would leak one
            # entry per attempt. Truncating to the depth before the push
            # removes this call's entry on any construction error, and leaves a
            # parent's entry in place. A pop would remove a parent's entry when
            # ``model_post_init`` has already popped this one.
            del stack[depth_before_init:]

        _add_missing_required_errors(
            entity_cls, descriptor_kwargs, shadow_kwargs, collected_errors
        )

        if collected_errors:
            raise ValidationError(collected_errors, codes=collected_codes)

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
        """Build an instance from ``data`` through the constructor.

        Every field check and default fill runs as in the constructor. The
        ``post`` invariants of an aggregate or a value object run too. An
        entity's invariants wait until an aggregate holds the entity. Each dict
        on a value object, ``_HasOne`` or ``_HasMany`` field, or in a list, set or
        dict of value objects, becomes an object of the class the field names. A
        ``from_dict`` that the nested class overrides runs in create mode only.
        ``data`` and the dicts inside it stay unchanged.

        Rebuild mode also takes ``init=False`` fields and the ``_version`` of an
        aggregate. It calls no ``auto`` generator and fills no time field, so it
        raises when the identifier, a time field or an ``auto()`` field is
        absent. It skips the length limit of a generated UUID identifier. An
        absent time field of an event-sourced aggregate or its entity stays
        unset, because an event sets it. Any other absent field takes its default or the value of its
        factory, and a required field with neither raises.

        Args:
            data: The field values, keyed by field name.
            rebuild: Whether ``data`` holds stored values, as ``to_dict()``
                returns them.

        Returns:
            The new instance.

        Raises:
            TypeError: ``data`` is not a dict.
            ValidationError: A value fails a check. Create mode also refuses a
                key that starts with an underscore or names an ``init=False``
                or ``@computed`` field. Rebuild mode refuses every underscore key but the
                ``_version`` of an aggregate and the link name to a
                parent, and an absent value that it does not generate. One error holds every failed key, field check and
                nested value object invariant of the whole tree. After a refused
                underscore or ``init=False`` key, a stored ``_version`` of the
                wrong type, an absent value that rebuild mode does not generate
                or a failed nested build, the error also names each
                child value of the wrong type among the values passed to
                the constructor. A class with its own ``__init__`` does not get
                these type errors. When the constructor call on the incomplete
                values raises an exception other than ``ValidationError``, such as
                a ``RuntimeError`` from a validator, the error leaves out the
                field checks of the outer class and keeps the rest. The invariants
                of an aggregate and its entities run only when all of those pass. The
                ``min_length``, ``max_length`` and ``validators`` rules of the
                aggregate's child entity fields run with them, and the error
                holds both failures. Create mode reports an omitted required
                child entity field with failed field checks too.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    @override
    def model_post_init(self, context: Any, /) -> None:
        if self.meta_.abstract is True:
            raise NotSupportedError(
                f"{self.__class__.__name__} class has been marked abstract"
                f" and cannot be instantiated"
            )
        check_held(self.__class__)

        ctx = _pop_init_context(_init_context)
        descriptor_kwargs: dict[str, Any] = ctx["descriptor_kwargs"]
        shadow_kwargs: dict[str, Any] = ctx["shadow_kwargs"]

        # ``model_construct()`` calls neither the class nor ``__init__``, so the
        # context then holds no ``children``.
        children: _SuppliedChildren = ctx.get("children") or _SuppliedChildren()

        _apply_hierarchy(self, ctx)

        _write_shadow_values(self, shadow_kwargs)
        failures: list[tuple[str, ValidationError]] = list(ctx.get("failures", ()))
        # A stored event replays as it was written, so the 36-character cap
        # leaves an ``@apply`` handler's identifiers alone.
        overflow = (
            None
            if _applying_to(self)
            else generated_identity_overflow(type(self), self.__dict__)
        )
        if overflow is not None:
            failures.append(overflow)
        field_values, association_values = _split_association_values(
            type(self), descriptor_kwargs
        )
        _assign_descriptor_values(self, field_values, failures)
        # A ``_HasMany`` or ``_HasOne`` setter links the given children to this
        # entity. The setters run only after every field value passes and no
        # association is given a child of another aggregate. This capture adds the
        # children that an ``__init__`` override or a validator supplied.
        if not failures:
            children.capture(association_values)
            for name, value in association_values.items():
                association = cast(Association, association_fields(self)[name])
                association.refuse_moving(self, value)
            _assign_descriptor_values(self, association_values, failures)
        _raise_descriptor_failures(self, failures, descriptor_kwargs, shadow_kwargs)

        self._discover_invariants()

        _init_reference_shadows(self)
        _load_associations(self)
        if _unchecked_cls.get() is not type(self):
            _raise_post_init_invariants(self, children)

        bind_fields(self)
        self._initialized = True

    def _discover_invariants(self) -> None:
        _register_invariants(type(self), self._invariants)

    def _update_data(self, *data_dict: dict[str, Any], **kwargs: Any) -> None:
        """Assign the values in ``data_dict`` and ``kwargs``, and raise one ``ValidationError`` for all failures."""
        errors: dict[str, list[str]] = {}
        codes: list[str] = []

        for data in data_dict:
            _ensure_template_dict(data)
            _collect_setattr_errors(self, data, errors, codes)

        _collect_setattr_errors(self, kwargs, errors, codes)

        if errors:
            logger.error(f"Errors on Update: {errors}")
            raise ValidationError(errors, codes=codes)

    def _run_invariants(
        self,
        stage: str,
        return_errors: bool = False,
        fired_codes: list[str] | None = None,
    ) -> dict[str, list[str]] | None:
        """Run the invariants of ``stage`` on this entity and its associated entities.

        With ``return_errors=True``, the method returns the error messages by
        field. Otherwise it raises ``ValidationError`` when an invariant fails.

        ``fired_codes`` collects the diagnostic code of every failing invariant,
        here and in child entities. The top-level raise, here or in
        ``model_post_init`` after construction, attaches them all. A caller
        that passes ``return_errors=True`` passes its own list. The raise here
        builds one when none is given.
        """
        if self._disable_invariant_checks:
            return {} if return_errors else None

        errors: dict[str, list[str]] = defaultdict(list)
        codes = fired_codes if fired_codes is not None else []

        failed_invariants = _run_own_invariants(self, stage, errors, codes)
        if stage == "post":
            for field_name, rule_messages in child_rule_errors(self).items():
                errors[field_name].extend(rule_messages)
        _run_association_invariants(self, stage, errors, codes)

        if return_errors:
            return dict(errors) if errors else {}

        if errors:
            # A plain dict, so a missing key raises KeyError on every path,
            # the same as the dict that construction raises.
            messages = dict(errors)
            # Only the outer raise site logs. Nested calls pass
            # ``return_errors=True`` and return before this point, so a failure
            # in an associated entity is logged once, for the root.
            self._emit_invariant_failed(stage, failed_invariants, messages)
            raise ValidationError(
                messages,
                codes=codes,
                location=type(self).__qualname__,
            )

        return None

    def _emit_invariant_failed(
        self,
        stage: str,
        failed_invariants: list[str],
        errors: dict[str, list[str]],
    ) -> None:
        """Log an ``invariant_failed`` WARNING on ``protean.security`` for each failed invariant.

        The method logs only while a message is being handled
        (``g.message_in_context`` is set).
        """
        # Imported here to break a circular import: ``domain/__init__.py`` ->
        # ``adapters`` -> ``core.projection`` -> ``core.entity``.
        from protean.domain.context import has_domain_context  # noqa: PLC0415

        # A failed invariant is a security signal only when it surfaces during
        # message handling. Fixtures, unit tests on raw aggregates, and code
        # that catches and retries stay off the channel.
        if not has_domain_context() or g.get("message_in_context") is None:
            return

        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        aggregate_id = str(getattr(self, id_field_name, "")) if id_field_name else ""
        # Fall back to field names so operators still see a useful signal when
        # the error came from nested state without a method name (e.g.
        # association-level errors collected recursively).
        names = failed_invariants or sorted(errors.keys())
        for invariant_name in names:
            log_security_event(
                SECURITY_EVENT_INVARIANT_FAILED,
                aggregate=self.__class__.__name__,
                aggregate_id=aggregate_id,
                invariant=invariant_name,
                stage=stage,
            )

    def _precheck(
        self, return_errors: bool = False, fired_codes: list[str] | None = None
    ) -> dict[str, list[str]] | None:
        return self._run_invariants(
            "pre", return_errors=return_errors, fired_codes=fired_codes
        )

    def _postcheck(
        self, return_errors: bool = False, fired_codes: list[str] | None = None
    ) -> dict[str, list[str]] | None:
        return self._run_invariants(
            "post", return_errors=return_errors, fired_codes=fired_codes
        )

    def _validate_status_transition(self, field_name: str, new_value: Any) -> None:
        """Raise ``ValidationError`` when the transitions map of ``field_name`` forbids ``new_value``.

        ``__setattr__`` calls it while invariant checks are active. The check
        is skipped inside ``atomic_change`` (deferred to ``__exit__``), during
        ``from_events`` replay, and during construction.
        """
        check_status_assignment(
            self, field_name, self.__dict__.get(field_name), new_value
        )

    def can_transition_to(self, field_name: str, target_value: Any) -> bool:
        """Return whether the status field ``field_name`` can move to ``target_value``.

        The method returns ``True`` for a field that is not a status field or
        has no transitions map.

        Raises:
            IncorrectUsageError: If ``field_name`` is not a field of the class.

        Example::

            if order.can_transition_to("status", OrderStatus.SHIPPED):
                order.ship(tracking_number="ABC123")
        """
        fields_dict = getattr(self.__class__, _FIELDS, {})
        if field_name not in fields_dict:
            raise IncorrectUsageError(
                f"{self.__class__.__name__} has no field `{field_name}`"
            )
        field_obj = fields_dict[field_name]
        if not isinstance(field_obj, ResolvedField):
            return True
        transitions = field_obj.transitions
        if transitions is None:
            return True

        current_value = getattr(self, field_name, None)
        if current_value is None:
            return True

        target = target_value.value if isinstance(target_value, Enum) else target_value
        current = (
            current_value.value if isinstance(current_value, Enum) else current_value
        )

        if current not in transitions:
            return False

        return target in transitions[current]

    def _snapshot_assignment(self, target: "Entity") -> list[_EntitySnapshot]:
        """Snapshot this entity before a plain, value object or ``_Reference`` write.

        With invariant checks off on ``target``, the post-check after the
        assignment does nothing, so there is nothing to undo. That covers
        event replay, and every assignment inside an ``atomic_change`` block,
        whose entry snapshot already holds this entity.

        A pre-check that another write runs can assign a field with checks on. The
        snapshot then joins that write, which undoes the assignment when it fails.
        """
        if target._disable_invariant_checks:
            return []
        # Later code in the same write can change a list or dict in place.
        in_open_change = bool(target._atomic_snapshots or target._open_writes)
        snapshots = [_snapshot_entity(self, copy_containers=in_open_change)]
        target._add_to_open_blocks(snapshots)
        return snapshots

    def _snapshot_association_change(
        self, target: "Entity", name: str, descriptor: Any, incoming: Any
    ) -> list[_EntitySnapshot]:
        """Snapshot what a change to the association ``name`` can touch.

        That is this entity and the ``incoming`` children with their own
        children, because the association links each incoming child to this
        entity. For a ``_HasOne``, the current child and its own children are
        included too, because a replacement drops them. So is each other loaded
        object of the current and the incoming child, because the change can write the
        link on it. A child list change passes the children it adds, moves or drops,
        and their other loaded objects, in ``incoming``. A new order of the same
        children passes none, so all of them are included. Otherwise the other
        children are left out, so repeated ``append`` calls do not copy the whole
        aggregate each time.

        With invariant checks off and no ``atomic_change`` block open, as in
        event replay, nothing can use the snapshot, so none is taken.
        """
        if target._disable_invariant_checks and not target._atomic_snapshots:
            return []
        cache = self._state.fields_cache
        assert isinstance(cache, dict)
        items = incoming if isinstance(incoming, list) else [incoming]
        if isinstance(descriptor, _HasOne):
            items = [*items, cache.get(name)]
            children = [item for item in items if item is not None]
            items += loaded_copies(descriptor, self, children)
        elif not items:
            items = cache.get(name) or []
        return [_snapshot_entity(self), *_snapshot_entity_trees(items)]

    def _add_to_open_blocks(self, snapshots: list[_EntitySnapshot]) -> None:
        """Add ``snapshots`` to every open ``atomic_change`` block and open write.

        The entry snapshot of a block holds only the entities present at entry, so
        a child linked inside the block is added here for the block to undo.
        """
        for block in self._atomic_snapshots:
            _add_missing_snapshots(block, snapshots)
        _add_to_open_writes(self, snapshots)

    def _refuse_child_change(self, name: str) -> None:
        """Raise when the child field ``name`` cannot change now."""
        refuse_event_sourced_assignment(self, name)
        refuse_frozen_child_change(self, name)

    def _change_children(
        self,
        field_obj: _HasMany,
        plan: Callable[[], tuple[list[Any], Callable[[], None]]],
    ) -> None:
        """Make one change to the child list of ``field_obj``, undoing it on failure.

        ``plan`` returns every child the change adds, moves or removes, with the other
        loaded objects whose link it writes, and the function that makes the change.
        It raises when the list cannot take the change.
        The root runs its invariant checks once before and once after the change.
        A shallow copy of an entity that has joined an aggregate runs its own
        invariants at the same two points. Any other entity that has never joined
        an aggregate runs its child field checks once after the change.
        The constructor runs its own checks and undoes nothing.
        """
        children, change = plan()
        if not self._initialized:
            change()
            return
        assert field_obj.field_name is not None
        target = self._root if self._root is not None else self
        snapshots = self._snapshot_association_change(
            target, field_obj.field_name, field_obj, children
        )
        target._add_to_open_blocks(snapshots)
        undo = _WriteUndo(target)
        undo.add(snapshots)
        with undo.on_failure():
            # A pre-check can change any entity of the aggregate. Its change joins
            # the snapshots, as in an open block. A change to a child list puts the
            # first plan out of date.
            with undo.collect_changes():
                check_before(target)
                children, change = plan()
                if snapshots:
                    self._snapshot_late_children(target, field_obj, children, undo)
            with _checks_off(target):
                change()
            # A ``post`` invariant can change the aggregate too, and cannot save it.
            with undo.collect_changes():
                check_after(target)

    def _snapshot_late_children(
        self,
        target: "Entity",
        field_obj: _HasMany,
        children: list[Any],
        undo: _WriteUndo,
    ) -> None:
        """Add a snapshot of each child in ``children`` that ``undo`` lacks to ``undo`` and every open block."""
        known = {id(snapshot.entity) for snapshot in undo.snapshots}
        late = [child for child in children if id(child) not in known]
        if late:
            assert field_obj.field_name is not None
            snapshots = self._snapshot_association_change(
                target, field_obj.field_name, field_obj, late
            )
            target._add_to_open_blocks(snapshots)
            undo.add(snapshots)

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)

        # During event replay only, drop an assignment to a reserved (removed)
        # field name. A retained ``@apply`` handler for a retired event can
        # still target a removed field. The live ``raise_`` path never sets
        # ``_replaying``, so a live write to a removed field still raises under
        # ``extra="forbid"``. A name that is neither a field nor reserved raises
        # too. A typo in a retained handler then stays an error.
        # ``Aggregate.__getattr__`` drops the list calls that change a
        # reserved name.
        if _drops_reserved_on_replay(self, name):
            return

        if name in self.__class__.model_fields and getattr(self, "_initialized", False):
            refuse_event_sourced_assignment(self, name)
            refuse_frozen_assignment(self, name)
            _refuse_clearing_required_link(self, name, value)
            if (
                is_tracked(value)
                and value._take_write_back()
                and value is self.__dict__.get(name)
            ):
                # ``tags += [...]`` ends by assigning the field its own list.
                # The ``+=`` call already checked the change, and a second
                # check would take the changed value for the value before the
                # change.
                self._state._mark_changed()
                _note_apply_assignment(self, name)
                return
            target, undo = _precheck_model_field(self, name, value)
            before = self.__dict__.get(name)

            try:
                with undo.on_failure():
                    super().__setattr__(name, value)
            except PydanticValidationError as e:
                raise validation_error_from_pydantic(e, type(self)) from e
            self.__dict__[name] = bind(self.__dict__[name], self, name)
            # The snapshot holds the link, so a failed post-check restores it.
            _drop_stale_links(self, name, before, self.__dict__[name])

            # A failed post-check undoes this assignment and the changes that its
            # invariants made to the same aggregate. An in-place change to another
            # list, dict or set field of this entity can stay.
            with undo.on_failure(), undo.collect_changes():
                check_after(target)

            self._state._mark_changed()
            _note_apply_assignment(self, name)
        elif getattr(self, "_initialized", False) and (
            (descriptor := self._get_class_descriptor(type(self), name)) is not None
        ):
            refuse_event_sourced_assignment(self, name)
            _set_descriptor_field(self, name, descriptor, value)
            # A child added below this one changes its own times only.
            if not isinstance(descriptor, Association):
                _note_apply_assignment(self, name)
        elif _is_shadow_field_write(self, name):
            refuse_event_sourced_assignment(self, name)
            _refuse_clearing_required_link(self, name, value)
            _snapshot_unchecked_write(self)
            _set_shadow_field(self, name, value)
        else:
            _refuse_flattened_value_object_name(self, name)
            super().__setattr__(name, value)

    @override
    def __delattr__(self, name: str) -> None:
        refuse_computed_assignment(self, name)
        if getattr(self, "_initialized", False) and _is_field_name(self, name):
            refuse_event_sourced_assignment(self, name)
            _refuse_clearing_required_link(self, name, None)
            if name in type(self).model_fields:
                refuse_frozen_assignment(self, name)
            _snapshot_unchecked_write(self)
        super().__delattr__(name)

    def _set_root_and_owner(self, root: Any, owner: Any) -> None:
        """Set the root and owner of this entity, and the root of every child below it.

        ``getattr`` reaches the child values that descriptors keep in
        ``state_.fields_cache``.
        """
        self._root = root
        self._owner = owner
        if root is not None:
            self._has_joined = True

        for field_name, field_obj in association_fields(self).items():
            if isinstance(field_obj, _HasMany):
                items = getattr(self, field_name, None) or []
                for item in items:
                    item._set_root_and_owner(root, self)
            elif isinstance(field_obj, _HasOne):
                item = getattr(self, field_name, None)
                if item is not None:
                    item._set_root_and_owner(root, self)

    def _stamp_added(self) -> None:
        """Set this entity's time roles when an ``@apply`` handler adds it to its parent.

        A child list change and the ``_HasOne`` assignment call it. ``on="create"``
        takes the event time while it holds no value, and ``on="save"`` takes it
        unless the handler assigned it in this run. Outside an ``@apply`` handler of
        the entity's aggregate, nothing changes.
        """
        run = _apply_run.get()
        if run is None or not _applying_to(self):
            return
        if run.time is not None:
            for name in time_role_fields(type(self), "create"):
                if self.__dict__.get(name) is None:
                    self.__dict__[name] = run.time
        _stamp_save_roles(self, run)

    def raise_(self, event: Any) -> None:
        """Raise an event in the aggregate cluster.

        The event is always registered on the aggregate root, wherever in the
        cluster it is raised. Aggregate overrides this method.
        """
        if event.meta_.part_of != self._root.__class__:
            raise ConfigurationError(
                f"Event `{event.__class__.__name__}` is not associated with"
                f" aggregate `{self._root.__class__.__name__}`"
            )

        self._root.raise_(event)

    @override
    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return False

        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        if id_field_name is None:
            return False

        return bool(getattr(self, id_field_name) == getattr(other, id_field_name))

    @override
    def __hash__(self) -> int:
        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        if id_field_name is None:
            return id(self)
        return hash(getattr(self, id_field_name))

    def to_dict(self) -> dict[str, Any]:
        """Return the entity's data as a dictionary.

        The dictionary leaves out ``_Reference`` fields, which hold navigation.
        """
        result: dict[str, Any] = {}
        time_roles = set(time_role_fields(type(self)))
        for fname, field_obj in getattr(self, _FIELDS, {}).items():
            if isinstance(field_obj, _Reference):
                continue

            # A time role of an event-sourced aggregate holds ``None`` before
            # its first event, and a read through the field would raise.
            value = (
                self.__dict__.get(fname)
                if fname in time_roles
                else _field_value(self, fname)
            )

            result[fname] = field_obj.as_dict(value)
        return result

    @classmethod
    def from_value_object(cls, vo: "ValueObject") -> Self:
        """Build an entity from a value object.

        A command or an event carries the values of an entity as a value object
        class that declares the same fields. The method turns such a value object
        back into an entity::

            class OrderItemData(ValueObject):
                sku: str
                quantity: int

            class PlaceOrder(Command, part_of=Order):
                items: list[OrderItemData]

            items = [OrderItem.from_value_object(item) for item in command.items]

        A ``None`` on an identifier or unique field is dropped, so an
        auto-generated identity field gets its default and passes validation.
        A ``None`` on a ``timestamp`` field is dropped, so the entity fills it
        from the domain clock. On an event-sourced aggregate, the entity takes
        no ``timestamp`` value from the value object, and the event whose
        ``@apply`` handler adds the entity sets it. These rules apply to a child
        in the value object too. An explicit ``None`` on any other field is
        kept. The entity takes the value object's value for an ``init=False``
        field.

        An entity with a ``timestamp`` field raises ``IncorrectUsageError``
        until every class in its ``part_of`` chain is registered and
        ``Domain.init()`` has resolved each string in the chain.
        """
        # The constructor's own check is too late here. ``init()`` on another
        # thread could resolve the chain after ``fill_generated_values`` checks
        # the cluster, and the entity would keep the value object's time.
        _refuse_unresolved_part_of(cls)
        data = vo.to_dict()
        fill_generated_values(cls, data)
        # The value object carries the values of an entity, ``init=False``
        # fields included, so the entity is rebuilt from them.
        return build_from_dict(cls, data, rebuild=True)

    @property
    def state_(self) -> _EntityState:
        """Lifecycle state of the entity: new, persisted, changed or destroyed.

        Protean sets the state. The entities of a state-stored aggregate, and the
        aggregate itself, have four boolean properties to read it through:

        | Property | ``True`` when |
        |----------|---------------|
        | ``is_new`` | No save has stored the entity yet. The next save of its aggregate inserts a row. |
        | ``is_persisted`` | The entity was loaded or saved. It stays ``True`` while the entity has unsaved changes. |
        | ``is_changed`` | A loaded or saved entity has unsaved changes. The next save of its aggregate updates its row. |
        | ``is_destroyed`` | A save or a delete has removed the entity's row. An entity taken out of its parent keeps its earlier state until that save. |

        An event-sourced aggregate and its entities have no rows. After a load,
        ``is_new`` is ``True`` and ``is_persisted`` is ``False`` for each of them.
        """
        return self._state

    @state_.setter
    def state_(self, value: _EntityState) -> None:
        self._state = value

    @override
    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> "Entity":
        """Copy the entity deeply, keeping its circular ``_root`` and ``_owner`` references."""
        # Pydantic's default ``__deepcopy__`` recurses without end on a back
        # reference in ``__pydantic_private__``. ``_root`` and ``_owner`` on an
        # aggregate root are such references.
        if memo is None:
            memo = {}

        existing: Entity | None = memo.get(id(self))
        if existing is not None:
            return existing
        return self._deep_copy(memo)

    def _deep_copy(self, memo: dict[int, Any], skip: Container[str] = ()) -> Self:
        """Return a deep copy that leaves out the values of the fields named in ``skip``."""
        cls = type(self)
        new_obj = cls.__new__(cls)
        memo[id(self)] = new_obj

        values = {k: v for k, v in self.__dict__.items() if k not in skip}
        extra = self.__pydantic_extra__
        if extra is not None:
            extra = {k: v for k, v in extra.items() if k not in skip}
        object.__setattr__(new_obj, "__dict__", copy.deepcopy(values, memo))
        object.__setattr__(new_obj, "__pydantic_extra__", copy.deepcopy(extra, memo))
        object.__setattr__(
            new_obj,
            "__pydantic_fields_set__",
            copy.copy(self.__pydantic_fields_set__),
        )

        private = getattr(self, "__pydantic_private__", None)
        if private is None:
            object.__setattr__(new_obj, "__pydantic_private__", None)
        else:
            # A write that is running on the source never ends on the copy.
            private = {**private, "_open_writes": []}
            object.__setattr__(
                new_obj,
                "__pydantic_private__",
                copy.deepcopy(private, memo),
            )

        bind_fields(new_obj)
        return new_obj

    @override
    def __copy__(self) -> Self:
        """Return a shallow copy with its own state and no root or owner.

        The copy holds the same child entities, which keep their root and owner.
        """
        copied = super().__copy__()
        # ``_set_root_and_owner`` would also detach the shared children.
        copied._root = None
        copied._owner = None
        copied._atomic_snapshots = []
        copied._open_writes = []
        # Event replay and an open ``atomic_change`` block reset these flags on
        # the source only.
        copied._disable_invariant_checks = False
        copied._replaying = False
        copied._state = self._state.copy()
        copied._temp_cache = AssociationCache(
            {name: changes.copy() for name, changes in self._temp_cache.items()}
        )
        # A shallow copy shares the field's lists, dicts and sets, which belong to
        # this entity, so a change through the copy would assign this entity.
        bind_fields(copied)
        return copied

    @override
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self:
        # Pydantic writes ``update`` into the copy's ``__dict__``, past
        # ``__setattr__`` and its checks.
        for name in update or ():
            if _is_field_name(self, name):
                refuse_event_sourced_assignment(self, name)
            _refuse_association_update(self, name)
        if deep and update and self._root is not self:
            # Pydantic builds this copy from ``__copy__``, which leaves out the
            # root and owner. A deep copy keeps a copy of each.
            copied = self._deep_copy({}, skip=update)
            _write_copy_update(copied, update)
        else:
            copied = super().model_copy(update=update, deep=deep)
        bind_fields(copied)
        return copied

    @override
    def __setstate__(self, state: dict[Any, Any]) -> None:
        super().__setstate__(state)
        # A write that was running on the pickled entity never ends on this one.
        self._open_writes = []
        # Save numbers start again in each process, so one from the process that
        # pickled the entity can be higher than every later save here.
        self._state.last_save = 0
        # Unpickling skips ``model_post_init``.
        bind_fields(self)

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    @override
    def __str__(self) -> str:
        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        if id_field_name:
            identifier = getattr(self, id_field_name)
            return "{} object ({})".format(
                self.__class__.__name__,
                f"{id_field_name}: {identifier}",
            )
        return f"{self.__class__.__name__} object"


# A user class may take one of these names, so the module names them too.
_ELEMENT_BASES = frozenset(
    {
        ("protean.core.entity", "Entity"),
        ("protean.core.aggregate", "Aggregate"),
    }
)


# A user subclass cannot replace these module-level functions with a method of
# the same name.


def maybe_inject_auto_id(cls: type[BaseModel]) -> None:
    """Refuse a field named ``id`` that is not the identifier, then add ``id`` when *cls* declares no identifier.

    See ``inject_id_when_undeclared`` for when ``id`` is added.

    Raises:
        IncorrectUsageError: *cls* declares a field named ``id`` that is not
            its identifier, also with ``abstract`` or ``auto_add_id_field=False``.
    """
    refuse_id_without_identifier_role(
        cls.__name__,
        {**vars(cls), **deferred_fields(cls)},
        inspect.get_annotations(cls),
    )
    inject_id_when_undeclared(cls)


def inject_id_when_undeclared(cls: type[BaseModel]) -> None:
    """Add an ``id`` field to *cls* when it and its ancestors declare no identifier field.

    A class whose own class keywords set ``abstract`` or turn
    ``auto_add_id_field`` off, and a class that annotates ``id`` itself, are
    left alone.
    """
    keywords = cls.__dict__.get(CLASS_KEYWORDS, {})
    if keywords.get("abstract") or keywords.get("auto_add_id_field") is False:
        return

    own_annots: dict[str, Any] = inspect.get_annotations(cls)

    if (
        _class_attrs_declare_identifier(cls)
        or any(_annotation_declares_identifier(a) for a in own_annots.values())
        # ``Domain.init()`` builds a deferred ``field()`` once its annotation
        # resolves, so its ``identifier`` option is not on a model field yet.
        or any(d.options.get("identifier") for d in deferred_fields(cls).values())
        or _ancestors_declare_identifier(cls)
    ):
        return

    if "id" not in own_annots:
        _inject_auto_id(cls, own_annots)


def _field_info_is_identifier(value: Any) -> bool:
    if not isinstance(value, FieldInfo):
        return False
    extra = value.json_schema_extra
    return isinstance(extra, dict) and bool(extra.get("identifier"))


def _class_attrs_declare_identifier(cls: type[BaseModel]) -> bool:
    return any(_field_info_is_identifier(value) for value in vars(cls).values())


def _annotation_declares_identifier(annot_value: Any) -> bool:
    """Return ``True`` when an annotation declares an identifier field.

    Handles ``Annotated`` written as a lazy string as well as a resolved type.
    """
    if isinstance(annot_value, str):
        double_quoted = '"identifier": True' in annot_value
        return double_quoted or "'identifier': True" in annot_value
    # A module without ``from __future__ import annotations`` gives a resolved
    # ``Annotated`` type. A plain class can carry an unrelated
    # ``__metadata__`` attribute, so the check calls ``get_origin``.
    if get_origin(annot_value) is Annotated:
        return any(_field_info_is_identifier(m) for m in annot_value.__metadata__)
    return False


def _ancestors_declare_identifier(cls: type[BaseModel]) -> bool:
    return any(
        getattr(fobj, "identifier", False)
        for parent in cls.__mro__[1:]
        for fobj in getattr(parent, _FIELDS, {}).values()
    )


def _inject_auto_id(cls: type[BaseModel], own_annots: dict[str, Any]) -> None:
    annots = dict(own_annots)
    annots["id"] = Annotated[str | int | UUID, BeforeValidator(_to_identity_form)]
    cls.__annotations__ = annots
    setattr(
        cls,
        "id",
        PydanticField(
            default_factory=_generate_identity,
            validate_default=True,
            json_schema_extra={
                "identifier": True,
                "_auto_generated": True,
            },
        ),
    )


class _InitValues(NamedTuple):
    """The values passed to ``__init__``, split by where they go."""

    kwargs: dict[str, Any]
    descriptor_kwargs: dict[str, Any]
    shadow_kwargs: dict[str, Any]


def _shadow_field_names(entity_cls: type[Entity]) -> set[str]:
    """Return the link field names of the ``_Reference`` fields, such as ``post_id``.

    A link that the class declares as a field is left out, so Pydantic checks it.
    Only these names are taken out of the ``__init__`` values. An unknown
    keyword still reaches Pydantic, which rejects it.
    """
    names: set[str] = set()
    for fobj in getattr(entity_cls, _FIELDS, {}).values():
        if isinstance(fobj, _Reference):
            names |= set(fobj._shadow_links())
    return names


def _declared_link_values(
    entity_cls: type[Entity], descriptor_kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Return the identifier of each given parent object whose link is a declared field, keyed by link.

    Pydantic then checks the identifier as it checks a value given by name.
    """
    values: dict[str, Any] = {}
    for name, parent in descriptor_kwargs.items():
        reference = getattr(entity_cls, _FIELDS, {}).get(name)
        if (
            isinstance(reference, _Reference)
            and reference.attribute_name in reference._declared_links
            and isinstance(parent, cast(type, reference.to_cls))
        ):
            identifier = getattr(parent, getattr(type(parent), _ID_FIELD_NAME))
            if identifier is not None:
                values[reference.attribute_name] = identifier
    return values


def _flattened_value_object_field(element_cls: type[Any], name: str) -> str | None:
    """Return the value object field that ``name`` flattens, or ``None``.

    ``name`` flattens a field when it is one of the field's stored column
    names, or a deeper name of a nested value object such as
    ``address_location_latitude``. A declared field, a ``_Reference`` link name
    and a class attribute flatten no field.
    """
    if name.startswith("_") or name in getattr(element_cls, _FIELDS, {}):
        return None
    if name in _shadow_field_names(element_cls) or any(
        name in vars(klass) for klass in element_cls.__mro__
    ):
        return None
    for field_name, field_obj in value_object_fields(element_cls).items():
        if is_flattened_name(field_obj, name):
            return field_name
    return None


def _flattened_value_object_error(
    element_cls: type[Any], name: str, field_name: str
) -> ValidationError:
    """Return the ``ValidationError`` for ``name``, which flattens ``field_name``.

    The error is keyed by ``name`` and tells the caller to pass the value object.
    """
    field_obj = fields(element_cls)[field_name]
    class_name = getattr(embedded_value_object_cls(field_obj), "__name__")
    return ValidationError({name: [f"Pass {field_name}={class_name}(...) instead"]})


def _pop_flattened_value_object_keys(
    element_cls: type[Any], kwargs: dict[str, Any]
) -> list[tuple[str, ValidationError]]:
    """Remove each flattened value object key from ``kwargs`` and return its error.

    Each entry is ``(key, error)``.
    """
    failures: list[tuple[str, ValidationError]] = []
    for name in list(kwargs):
        field_name = _flattened_value_object_field(element_cls, name)
        if field_name is not None:
            del kwargs[name]
            failures.append(
                (name, _flattened_value_object_error(element_cls, name, field_name))
            )
    return failures


def _refuse_flattened_value_object_name(element: Any, name: str) -> None:
    """Raise when ``name`` flattens a value object field of ``element``.

    Raises:
        ValidationError: Keyed by ``name``, telling the caller to assign the
            value object.
    """
    field_name = _flattened_value_object_field(type(element), name)
    if field_name is not None:
        raise _flattened_value_object_error(type(element), name, field_name)


def _separate_init_kwargs(
    values: dict[str, Any],
    shadow_names: set[str],
    is_descriptor: Callable[[str], bool],
    into: _InitValues,
) -> None:
    for name in list(values):
        if name in shadow_names:
            into.shadow_kwargs[name] = values.pop(name)
        elif is_descriptor(name):
            into.descriptor_kwargs[name] = values.pop(name)


def _refuse_unresolved_part_of(entity_cls: type) -> None:
    """Raise when ``entity_cls`` has a time-role field and its ``part_of`` chain is incomplete.

    An abstract class passes, because the constructor refuses it with its own
    error.

    Raises:
        IncorrectUsageError: A class in the chain is not registered in a domain
            or waits for ``Domain.init()``, or the chain ends on a string.
    """
    if not time_role_fields(entity_cls) or entity_cls.meta_.abstract:  # type: ignore[attr-defined]
        return
    element: Any = entity_cls
    seen: set[type] = set()
    while isinstance(element, type) and element not in seen:
        seen.add(element)
        # Registration sets ``is_event_sourced``, so an unregistered aggregate
        # would count as outside event sourcing.
        check_held(element)
        element = getattr(getattr(element, "meta_", None), "part_of", None)
    if isinstance(element, str):
        name = entity_cls.__name__
        raise IncorrectUsageError(
            f"`{name}` belongs to `{element}`, which is not resolved to a class "
            f"yet. Call `domain.init()` before building `{name}`."
        )


def _split_init_values(
    kwargs: dict[str, Any],
    shadow_names: set[str],
    is_descriptor: Callable[[str], bool],
) -> _InitValues:
    """Split the keyword arguments passed to ``__init__``.

    Shadow field and descriptor keys are popped from ``kwargs`` in place. The
    returned ``kwargs`` holds the remaining keys.
    """
    values = _InitValues(kwargs, {}, {})
    _separate_init_kwargs(kwargs, shadow_names, is_descriptor, values)
    return values


def _has_shadow_value(field_obj: Any, shadow_kwargs: dict[str, Any]) -> bool:
    """Return ``True`` when the link field of ``field_obj`` was given.

    For example ``region_id`` for a ``region`` Reference.
    """
    return field_obj.get_attribute_name() in shadow_kwargs


def _add_missing_required_errors(
    element_cls: type[Any],
    descriptor_kwargs: dict[str, Any],
    shadow_kwargs: dict[str, Any],
    collected_errors: dict[str, list[str]],
) -> None:
    """Add an ``is required`` error for each required descriptor field not given.

    Covers the ``_Reference`` fields and the child entity fields of an entity or
    aggregate class. A ``_Reference`` also counts as given when its link field
    was passed.
    """
    for field_name, field_obj in getattr(element_cls, _FIELDS, {}).items():
        if (
            isinstance(field_obj, _Reference)
            and getattr(field_obj, "required", False)
            and field_name not in descriptor_kwargs
            and not _has_shadow_value(field_obj, shadow_kwargs)
        ):
            collected_errors.setdefault(field_name, []).append("is required")
        rules = child_rules(field_obj)
        if (
            rules is not None
            and rules.required
            and field_name not in descriptor_kwargs
            and not is_rebuilding()
        ):
            collected_errors.setdefault(field_name, []).append(
                rules.error_messages.get("required", "is required")
            )


def _merge_validation_error(
    errors: dict[str, list[str]],
    codes: list[str],
    name: str,
    err: ValidationError,
) -> None:
    """Add the messages and codes of ``err``, raised by descriptor field ``name``.

    Dict messages are already keyed by field. A string or a list of messages,
    which an overridden ``_cast_to_type`` or ``_load`` can raise, goes under
    ``name``.
    """
    if isinstance(err.messages, dict):
        merge_field_messages(errors, err.messages)
    else:
        merge_field_messages(errors, flatten_field_messages(name, err.messages))
    codes.extend(err.codes)


def _split_association_values(
    entity_cls: type[Entity], descriptor_kwargs: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    field_values: dict[str, Any] = {}
    association_values: dict[str, Any] = {}
    for name, value in descriptor_kwargs.items():
        descriptor = Entity._get_class_descriptor(entity_cls, name)
        if isinstance(descriptor, Association):
            association_values[name] = value
        else:
            field_values[name] = value
    return field_values, association_values


def _collect_descriptor_errors(
    entity_cls: type[Entity],
    descriptor_kwargs: dict[str, Any],
    collected_errors: dict[str, list[str]],
    collected_codes: list[str],
) -> None:
    """Add the errors and codes of each descriptor value that fails to load.

    Covers the descriptor fields that run field validators
    (``ValueObjectList``, ``_Reference``). Each value is loaded and validated and
    never assigned, so the entity is left untouched.
    """
    for name, value in descriptor_kwargs.items():
        descriptor = Entity._get_class_descriptor(entity_cls, name)
        if not isinstance(descriptor, _Field):
            continue
        try:
            descriptor._load(value)
        except ValidationError as err:
            _merge_validation_error(collected_errors, collected_codes, name, err)


def _collect_identity_overflow(
    element_cls: type[Any],
    values: dict[str, Any],
    collected_errors: dict[str, list[str]],
    collected_codes: list[str],
) -> None:
    """Add the error and code of an identifier in ``values`` over the 36-character cap.

    An identifier that already has an error keeps only that one.
    """
    overflow = generated_identity_overflow(element_cls, values)
    if overflow is not None and overflow[0] not in collected_errors:
        _merge_validation_error(collected_errors, collected_codes, *overflow)


def _assign_descriptor_values(
    entity: Any,
    descriptor_kwargs: dict[str, Any],
    failures: list[tuple[str, ValidationError]],
) -> None:
    """Set each descriptor value on ``entity`` through its descriptor.

    Tries every value and adds ``(field name, error)`` to ``failures`` for
    each value that failed.
    """
    for name, value in descriptor_kwargs.items():
        # ``object.__setattr__`` runs the descriptor's ``__set__`` directly,
        # bypassing the entity's ``__setattr__``, which hands names that are
        # not Pydantic model fields to Pydantic.
        try:
            object.__setattr__(entity, name, value)
        except ValidationError as err:
            failures.append((name, err))


def _raise_descriptor_failures(
    element: Element,
    failures: list[tuple[str, ValidationError]],
    descriptor_kwargs: dict[str, Any],
    shadow_kwargs: dict[str, Any],
) -> None:
    """Raise one ``ValidationError`` for the descriptor values in ``failures``.

    The error holds every failure's messages and codes, and an ``is required``
    error for each required descriptor field not given. It keeps the failing
    field's ``location`` when exactly one field failed. Returns when
    ``failures`` is empty.
    """
    if not failures:
        return
    errors: dict[str, list[str]] = {}
    codes: list[str] = []
    for name, err in failures:
        _merge_validation_error(errors, codes, name, err)
    # ``__init__`` adds the missing-required errors only after
    # ``model_post_init`` returns, so add them here before raising.
    _add_missing_required_errors(
        type(element), descriptor_kwargs, shadow_kwargs, errors
    )
    # A location names one raise site, so it carries over only when a single
    # field failed.
    raise ValidationError(
        errors,
        codes=codes,
        location=failures[0][1].location if len(failures) == 1 else None,
    )


def _pop_init_context(local: threading.local) -> dict[str, Any]:
    """Pop the init context ``__init__`` pushed onto ``local.stack``.

    Returns empty descriptor and shadow kwargs and no owner or root when the
    stack is empty.
    """
    stack: list[dict[str, Any]] = getattr(local, "stack", [])
    if stack:
        return stack.pop()
    return {"descriptor_kwargs": {}, "shadow_kwargs": {}, "owner": None, "root": None}


def _apply_hierarchy(entity: Entity, ctx: dict[str, Any]) -> None:
    """Set the owner, root and version the init context carries."""
    owner = ctx["owner"]
    root = ctx["root"]
    version_value = ctx.get("_version")
    if owner is not None:
        entity._owner = owner
    if root is not None:
        entity._root = root
    if version_value is not None:
        entity._version = version_value


def _write_shadow_values(instance: BaseModel, shadow_kwargs: dict[str, Any]) -> None:
    """Write shadow field values straight into ``__dict__``, bypassing Pydantic."""
    for name, value in shadow_kwargs.items():
        instance.__dict__[name] = value  # pyright: ignore[reportIndexIssue]


def _init_reference_shadows(entity: Entity) -> None:
    """Set each ``_Reference`` shadow field not yet in ``__dict__`` to ``None``."""
    for base_ref_obj in reference_fields(entity).values():
        ref_obj = cast(_Reference, base_ref_obj)
        for shadow_name, _shadow in ref_obj.link_fields():
            if shadow_name not in entity.__dict__:
                entity.__dict__[shadow_name] = None  # pyright: ignore[reportIndexIssue]


def _load_associations(entity: Entity) -> None:
    """Load each association of ``entity``."""
    for field_name in association_fields(entity):
        getattr(entity, field_name)  # Reading the attribute loads the association.


def _refuse_association_update(entity: Entity, name: str) -> None:
    """Raise ``IncorrectUsageError`` when ``name`` is a ``_HasOne`` or ``_HasMany`` field of ``entity``."""
    association = association_fields(entity).get(name)
    if association is None:
        return
    advice = f"assign `{name}`"
    if isinstance(association, _HasMany):
        advice += f" or call `{name}.append(...)`"
    raise IncorrectUsageError(
        f"`{type(entity).__name__}.{name}` is a {association.noun}, "
        f"so `model_copy(update=...)` cannot change it. Remove `{name}` "
        f"from `update`, then {advice} on the copy."
    )


def _write_copy_update(copied: Entity, update: Mapping[str, Any]) -> None:
    """Write ``update`` into ``copied`` without validation, as Pydantic's ``model_copy`` does."""
    copied.__dict__.update(update)
    copied.__pydantic_fields_set__.update(update)


def _raise_child_rule_errors(entity: Entity) -> None:
    """Raise one error for every child field of ``entity`` that breaks its rules."""
    errors = child_rule_errors(entity)
    if errors:
        raise ValidationError(errors, location=type(entity).__qualname__)


# The entity class that ``_post_invariants_off`` names.
_unchecked_cls: ContextVar[type[Any] | None] = ContextVar(
    "_unchecked_cls", default=None
)


@contextmanager
def _post_invariants_off(element_cls: type[Any]) -> Iterator[None]:
    """Construct instances of ``element_cls`` in the block without the checks that follow construction.

    For an aggregate, the skipped checks are the ``post`` invariants of the
    instance and of its children, and the children are not marked as joined. For
    a child entity, they are its child field checks. The caller runs the skipped
    checks later. A subclass of ``element_cls`` still runs its checks, and a
    nested value object still runs its invariants.
    """
    token = _unchecked_cls.set(element_cls)
    try:
        yield
    finally:
        _unchecked_cls.reset(token)


def rebuild_without_invariants[T](element_cls: type[T], values: Mapping[str, Any]) -> T:
    """Build an instance as ``from_dict`` does in rebuild mode, without the checks that follow construction.

    The field checks of rebuild mode and the invariants of nested value objects
    still run. The caller runs the skipped checks on the entity that takes the
    values.
    """
    with _post_invariants_off(element_cls):
        return build_from_dict(element_cls, dict(values), rebuild=True)


def _raise_post_init_invariants(entity: Entity, children: _SuppliedChildren) -> None:
    """Run the checks that follow construction and raise their errors.

    An aggregate runs its post invariants and those of its children. A child
    entity runs its child field checks only.
    """
    if entity.element_type != DomainObjects.AGGREGATE:
        _raise_child_rule_errors(entity)
        return
    children.mark_joined(entity)
    raise_post_invariants(entity)


def raise_post_invariants(entity: Entity) -> None:
    """Run the post invariants of ``entity`` and its children and raise their errors.

    An unattached child runs its child field checks only.
    """
    if _is_unattached(entity):
        _raise_child_rule_errors(entity)
        return
    fired_codes: list[str] = []
    errors = entity._run_invariants("post", return_errors=True, fired_codes=fired_codes)
    if errors:
        raise ValidationError(
            errors,
            codes=fired_codes,
            location=type(entity).__qualname__,
        )


def _is_unattached(entity: Entity) -> bool:
    """Return whether ``entity`` is a child that no aggregate has held yet.

    A child whose link an association is writing counts as unattached while it
    has no root, because the link can still name its previous parent.
    """
    # An aggregate has no root until its construction ends.
    if entity._root is not None or entity.element_type == DomainObjects.AGGREGATE:
        return False
    return not entity._has_joined or is_linked_now(entity)


def check_before(target: Entity) -> None:
    """Run the ``pre`` invariants of ``target`` before a change.

    An unattached child runs none, because its invariants can read the parent.
    """
    if not _is_unattached(target):
        target._precheck()


def _check_before_write(target: Entity) -> _WriteUndo:
    """Run ``check_before`` and return what undoes the changes of the invariants.

    When one of them raises, their changes to the aggregate of ``target`` are undone.
    """
    undo = _WriteUndo(target)
    with undo.on_failure(), undo.collect_changes():
        check_before(target)
    return undo


def check_after(target: Entity) -> None:
    """Run the ``post`` invariants of ``target`` after a change.

    An unattached child runs its child field checks only.
    """
    if not _is_unattached(target):
        target._postcheck()
    else:
        _raise_child_rule_errors(target)


def _collect_setattr_errors(
    entity: Entity,
    values: dict[str, Any],
    errors: dict[str, list[str]],
    codes: list[str],
) -> None:
    for field_name, val in values.items():
        try:
            setattr(entity, field_name, val)
        except ValidationError as err:
            _merge_validation_error(errors, codes, field_name, err)


def _run_own_invariants(
    entity: Entity,
    stage: str,
    errors: dict[str, list[str]],
    codes: list[str],
) -> list[str]:
    """Run ``entity``'s own invariants for ``stage`` and return the failed names.

    Each failure adds its messages to ``errors`` and its code to ``codes``.
    """
    failed_invariants: list[str] = []
    for method_name, invariant_method in entity._invariants.get(stage, {}).items():
        try:
            invariant_method(entity)
        except ValidationError as err:
            failed_invariants.append(method_name)
            codes.append(_invariant_code(invariant_method, stage))
            # Invariant failures always raise the dict form of ``messages``.
            err_messages = cast("dict[str, list[str]]", err.messages)
            for field_name in err_messages:
                errors[field_name].extend(err_messages[field_name])
    return failed_invariants


def _association_items(value: Any) -> list[Any]:
    """Return the children an association value holds, as a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _child_invariant_errors(
    item: Entity, stage: str, codes: list[str]
) -> dict[str, list[str]] | None:
    """Run a child entity's invariants for ``stage`` and return its errors."""
    if stage == "pre":
        return item._precheck(return_errors=True, fired_codes=codes)
    return item._postcheck(return_errors=True, fired_codes=codes)


def _run_association_invariants(
    entity: Entity,
    stage: str,
    errors: dict[str, list[str]],
    codes: list[str],
) -> None:
    """Run the invariants of every child in ``entity``'s associations.

    Children's errors go into ``errors`` and their codes into ``codes``.
    """
    for field_name, field_obj in declared_fields(entity).items():
        if not isinstance(field_obj, Association):
            continue
        for item in _association_items(getattr(entity, field_name)):
            item_errors = _child_invariant_errors(item, stage, codes)
            if item_errors:
                for sub_field, error_list in item_errors.items():
                    errors[sub_field].extend(error_list)


def _drops_reserved_on_replay(entity: Entity, name: str) -> bool:
    """Return ``True`` when event replay must drop a write to a reserved name."""
    return bool(getattr(entity, "_replaying", False)) and name in getattr(
        type(entity).meta_, "reserved", ()
    )


def _as_identity(entity: Element, name: str, value: Any) -> Any:
    """Return *value* in the form the identifier field *name* holds.

    A value the field cannot hold returns unchanged.
    """
    id_field_obj = getattr(entity.__class__, _FIELDS, {}).get(name)
    try:
        return identity_value(id_field_obj, value)
    except ValidationError:
        return value


def _precheck_model_field(
    entity: Entity, name: str, value: Any
) -> tuple[Entity, _WriteUndo]:
    """Run the checks before a model field write and snapshot ``entity``.

    Returns the entity whose invariants guard the write (the aggregate root,
    or ``entity`` itself) and what undoes the write and the changes that the
    ``pre`` invariants made to the same aggregate.
    """
    id_field_name = getattr(entity.__class__, _ID_FIELD_NAME, None)
    if name == id_field_name:
        existing = getattr(entity, name, None)
        if existing is not None and _as_identity(entity, name, value) != existing:
            raise InvalidOperationError("Identifiers cannot be changed once set")

    target = entity._root if entity._root is not None else entity

    if not target._disable_invariant_checks:
        entity._validate_status_transition(name, value)

    undo = _check_before_write(target)
    # An entity that a ``pre`` invariant changed keeps its earlier snapshot.
    undo.add(entity._snapshot_assignment(target))
    return target, undo


def _set_descriptor_field(
    entity: Entity, name: str, descriptor: Any, value: Any
) -> None:
    """Write a descriptor field through the descriptor protocol, with checks.

    The write, and what its invariants changed in the same aggregate, is undone when
    the write or the post-check raises. After a ``_Reference`` write, an in-place
    change that a ``post`` invariant made to a list, dict or set field of ``entity`` can
    stay. Assigning a ``_HasMany`` field the list it holds changes nothing, so
    ``items += [item]`` records one add.
    """
    refuse_frozen_child_change(entity, name)
    if isinstance(descriptor, _HasMany):
        if value is None or value is not descriptor.get_cached_value(entity, None):
            # The field checks and undoes the change itself.
            object.__setattr__(entity, name, value)
            entity._state._mark_changed()
        return
    if isinstance(descriptor, Association):
        # A refused child must raise before its snapshot joins an open block.
        # ``refuse_moving`` passes a value of the wrong type.
        check_assigned_type(descriptor, value)
        descriptor.refuse_moving(entity, value)
    target = entity._root if entity._root is not None else entity
    undo = _check_before_write(target)
    if isinstance(descriptor, Association):
        own = entity._snapshot_association_change(target, name, descriptor, value)
        target._add_to_open_blocks(own)
    else:
        own = entity._snapshot_assignment(target)
    # An entity that a ``pre`` invariant changed keeps its earlier snapshot.
    undo.add(own)
    with undo.on_failure():
        if isinstance(descriptor, Association):
            # ``__set__`` links the child, which runs the ``pre`` invariants again,
            # and then runs the post-check itself.
            with undo.collect_changes():
                object.__setattr__(entity, name, value)
        else:
            object.__setattr__(entity, name, value)
            with undo.collect_changes():
                check_after(target)
    entity._state._mark_changed()


def _is_field_name(entity: Entity, name: str) -> bool:
    """Return whether ``name`` is a model field, a descriptor field or a shadow field of ``entity``."""
    return (
        name in type(entity).model_fields
        or entity._get_class_descriptor(type(entity), name) is not None
        or _is_shadow_field_write(entity, name)
    )


def _is_shadow_field_write(entity: Entity, name: str) -> bool:
    """Return ``True`` when ``name`` is a shadow field set in ``model_post_init``.

    For example ``post_id`` for a ``_Reference`` descriptor.
    """
    return (
        bool(getattr(entity, "_initialized", False))
        and not name.startswith("_")
        and name in entity.__dict__
    )


def _drop_stale_links(entity: Entity, name: str, before: Any, after: Any) -> None:
    """Drop each linked object whose foreign key ``name`` moved from ``before`` to ``after``."""
    for field_obj in reference_fields(entity).values():
        reference = cast(_Reference, field_obj)
        if name == reference.get_attribute_name() or name in reference.extra_links:
            reference.drop_link_if_changed(entity, name, before, after)


def _refuse_clearing_required_link(entity: Entity, name: str, value: Any) -> None:
    """Raise ``ValidationError`` when a ``value`` of ``None`` in ``name`` leaves a required ``_Reference`` with no link.

    ``name`` is the ``_Reference`` or one of its links. The rule covers an
    event-sourced aggregate and its entities, because their events could not
    load afterwards. The rule does not apply during a replay, since a later
    event can set the link again. It does not apply when an association removes
    a child from its parent.
    """
    if (
        value is not None
        or is_linking_child(entity, name)
        or not _in_event_sourced_cluster(type(entity))
        or getattr(applying_aggregate.get(), "_replaying", False)
    ):
        return
    for field_name, field_obj in reference_fields(entity).items():
        reference = cast(_Reference, field_obj)
        links = [link for link, _ in reference.link_fields()]
        if not reference.required or name not in (field_name, *links):
            continue
        held = {link for link in links if entity.__dict__.get(link) is not None}
        if held and (name == field_name or held == {name}):
            reference.fail("required")


def _snapshot_unchecked_write(entity: Entity) -> None:
    """Add a snapshot of ``entity`` to every open write of its aggregate that lacks one.

    A shadow field write and a ``del`` of a field take no snapshot of their own, so
    an enclosing write needs this one to undo them.
    """
    target = entity._root if entity._root is not None else entity
    # The copy of the containers is slow, so take it only when a write needs it.
    if any(
        all(snapshot.entity is not entity for snapshot in write)
        for write in target._open_writes
    ):
        _add_to_open_writes(target, [_snapshot_entity(entity)])


def _set_shadow_field(entity: Entity, name: str, value: Any) -> None:
    """Write a shadow field straight into ``__dict__`` and mark ``entity`` changed.

    Writing to ``__dict__`` bypasses Pydantic's ``validate_assignment``.
    """
    _drop_stale_links(entity, name, entity.__dict__.get(name), value)
    entity.__dict__[name] = value  # pyright: ignore[reportIndexIssue]
    if hasattr(entity, "_state"):
        entity._state._mark_changed()


def _takes_none(entity_cls: type[Entity], name: str) -> bool:
    annotation = entity_cls.model_fields[name].annotation
    return annotation is Any or _split_optional(annotation)[1]


def _write_declared_link(entity: Entity, name: str, value: Any) -> None:
    """Write ``value`` to ``name``, a declared field that holds the link of a ``_Reference``.

    On a built entity, the field's own checks run. The caller runs the
    invariants. During construction, ``_declared_link_values`` already gave the
    field the parent's identifier, and a field that takes no ``None`` keeps its
    value.

    Raises:
        ValidationError: The field of a built entity refuses ``value``.
    """
    if entity._initialized:
        with _checks_off(entity._root if entity._root is not None else entity):
            setattr(entity, name, value)
    elif value is None and _takes_none(type(entity), name):
        entity.__dict__[name] = None  # pyright: ignore[reportIndexIssue]


def _clear_declared_link(entity: Entity, name: str) -> None:
    """Set the declared link field ``name`` to ``None``, unless the field is frozen or takes no ``None``."""
    if _takes_none(type(entity), name) and not _is_frozen_now(entity, name):
        # An assignment would run the invariants halfway through the change.
        _set_shadow_field(entity, name, None)


def entity_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build an entity class from ``element_cls`` and its options.

    Domain registration calls it. A negative ``limit`` becomes ``None``. A
    concrete entity gets a ``_Reference`` to its ``part_of`` element unless it
    declares a ``_Reference`` to that element or a field under the generated
    ``_Reference``'s name. While ``part_of`` or a declared target is a class name,
    a match by class name counts as a ``_Reference`` to that element, and
    ``domain.init()`` decides again from the resolved classes. The returned
    class records its ``@invariant`` methods.

    Raises:
        IncorrectUsageError: A concrete entity declares a unique or identifier
            ``str`` field with no ``max_length``. An ``auto()`` identifier on
            the ``uuid`` identity strategy needs none.
    """
    if "limit" in opts and opts["limit"] is not None and opts["limit"] < 0:
        opts["limit"] = None

    base_cls = Entity

    element_cls = _derive_element_class(element_cls, base_cls, **opts)
    reject_raw_indexes(element_cls)

    # ``_derive_element_class`` returns an ``Entity`` subclass. The cast
    # makes the entity-only surface (``meta_``, ``_invariants``,
    # ``declared_fields``) visible to static checkers.
    entity_cls = cast(type[Entity], element_cls)

    # An abstract entity is a base for other entities, which name the aggregate.
    if not entity_cls.meta_.abstract:
        if not entity_cls.meta_.part_of:
            raise IncorrectUsageError(
                f"Entity `{entity_cls.__name__}` needs to be associated with an Aggregate"
            )

        _check_part_of_kind(entity_cls)
        _ensure_part_of_reference(entity_cls)
        _bind_reference_shadows(entity_cls)
        refuse_unbounded_key_strings(entity_cls, domain)

    _register_invariants(entity_cls, entity_cls._invariants)

    return element_cls


def _reference_field_name(part_of: Any) -> str:
    """Return the name of the auto-generated ``_Reference`` to ``part_of``.

    ``part_of`` is a class or a class name.
    """
    if isinstance(part_of, str):
        return inflection.underscore(part_of)
    return inflection.underscore(part_of.__name__)


def _is_inherited_parent_reference(
    entity_cls: type[Entity], name: str, field_obj: Any
) -> bool:
    return (
        isinstance(field_obj, _Reference)
        and field_obj._auto_generated
        and vars(entity_cls).get(name) is not field_obj
        and same_target(field_obj.to_cls, entity_cls.meta_.part_of)
    )


def _ensure_part_of_reference(entity_cls: type[Entity]) -> None:
    """Add a ``_Reference`` to the ``part_of`` element unless one is declared.

    A declared field under the ``_Reference``'s name also stops it. When a field
    of the parent holds the entity, the parent or the domain raises on that
    declared field, as ``check_child_clashes`` and ``wire_child_links`` state.

    ``same_target`` matches a class name to any class of that name. A second
    call, once ``part_of`` and the declared targets are classes, adds a
    ``_Reference`` that such a match stopped.
    """
    part_of = entity_cls.meta_.part_of
    field_name = _reference_field_name(part_of)
    # The parent's fields name the links of the ``_Reference``, and they can differ
    # for a base class and its subclass. So a subclass gets its own.
    declared = {
        name: field_obj
        for name, field_obj in declared_fields(entity_cls).items()
        if not _is_inherited_parent_reference(entity_cls, name, field_obj)
    }
    if field_name in declared or any(
        isinstance(field_obj, _Reference) and same_target(field_obj.to_cls, part_of)
        for field_obj in declared.values()
    ):
        return

    reference_field = _Reference(entity_cls.meta_.part_of)
    reference_field._auto_generated = True

    setattr(entity_cls, field_name, reference_field)

    # ``setattr`` does not call ``__set_name__``.
    reference_field.__set_name__(entity_cls, field_name)

    field_objects = getattr(entity_cls, _FIELDS)
    field_objects[field_name] = reference_field
    setattr(entity_cls, _FIELDS, field_objects)


def _bind_reference_shadows(entity_cls: type[Entity]) -> None:
    """Bind the shadow field of each ``_Reference`` field to ``entity_cls``."""
    for field_obj in getattr(entity_cls, _FIELDS, {}).values():
        if isinstance(field_obj, _Reference):
            shadow_field_name, shadow_field = field_obj.get_shadow_field()
            if shadow_field_name is not None:
                shadow_field.__set_name__(entity_cls, shadow_field_name)


_INVARIANT_STAGE_CODES: dict[str, DiagnosticCode] = {
    "pre": DiagnosticCode.INVARIANT_PRE_FAILED,
    "post": DiagnosticCode.INVARIANT_POST_FAILED,
}


def _invariant_code(method: Callable[..., Any], stage: str) -> str:
    custom = getattr(method, "_invariant_code", None)
    if custom is not None:
        return str(custom)
    return _INVARIANT_STAGE_CODES[stage].value


def _mark_invariant(
    func: Callable[..., Any], stage: str, code: DiagnosticCode | str | None
) -> Callable[..., Any]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return func(*args, **kwargs)

    setattr(wrapper, "_invariant", stage)
    # An empty code counts as none given, so the failure carries the stage
    # default.
    if code:
        setattr(wrapper, "_invariant_code", code)
    return wrapper


class invariant:
    """Decorators that mark a method as a pre or post invariant."""

    @staticmethod
    def pre(
        func: Callable[..., Any] | None = None,
        *,
        code: DiagnosticCode | str | None = None,
    ) -> Callable[..., Any]:
        """Mark a method as a pre-condition invariant.

        Use it bare as ``@invariant.pre``, or pass ``code`` to set the
        diagnostic code of a failure: ``@invariant.pre(code=...)``. Without
        ``code``, a failure in an aggregate, entity or domain service carries
        the default ``INVARIANT_PRE_FAILED``.
        """

        def decorate(f: Callable[..., Any]) -> Callable[..., Any]:
            return _mark_invariant(f, "pre", code)

        return decorate(func) if func is not None else decorate

    @staticmethod
    def post(
        func: Callable[..., Any] | None = None,
        *,
        code: DiagnosticCode | str | None = None,
    ) -> Callable[..., Any]:
        """Mark a method as a post-condition invariant.

        Use it bare as ``@invariant.post``, or pass ``code`` to set the
        diagnostic code of a failure: ``@invariant.post(code=...)``. Without
        ``code``, a failure in an aggregate, entity or domain service carries
        the default ``INVARIANT_POST_FAILED``. A failure in a value object
        carries ``VALUE_OBJECT_INVARIANT_FAILED``.
        """

        def decorate(f: Callable[..., Any]) -> Callable[..., Any]:
            return _mark_invariant(f, "post", code)

        return decorate(func) if func is not None else decorate


def refuse_frozen_child_change(entity: Entity, field_name: str) -> None:
    """Raise ``ValidationError`` when ``field_name`` is a frozen child entity field of a built entity.

    The constructor, a load, a rebuild and an ``@apply`` handler set the field.
    """
    text = frozen_text(getattr(type(entity), _FIELDS, {}).get(field_name))
    if (
        text is None
        or not getattr(entity, "_initialized", False)
        or is_rebuilding()
        or _applying_to(entity)
    ):
        return
    raise ValidationError({field_name: [text]})


def _is_frozen_now(element: Any, field_name: str) -> bool:
    """Return whether ``field_name`` is frozen and no exception lets a write through.

    A write passes inside an ``@apply`` handler of the aggregate that holds the
    element.
    """
    field_obj = getattr(type(element), _FIELDS, {}).get(field_name)
    if not (isinstance(field_obj, ResolvedField) and field_obj.frozen):
        return False
    return not _applying_to(element)


def refuse_frozen_assignment(element: Any, field_name: str) -> None:
    """Raise ``ValidationError`` when ``_is_frozen_now`` holds for ``field_name``.

    The caller runs it on a model field write or delete after the element is
    built, and after ``refuse_event_sourced_assignment``, so the field keeps its
    value.
    """
    if not _is_frozen_now(element, field_name):
        return
    text = field_text(type(element), field_name, "frozen")
    if text is None:
        text = "is frozen and cannot be changed"
    raise ValidationError({field_name: [text]})


def refuse_event_sourced_assignment(element: Entity, field_name: str) -> None:
    """Raise ``IncorrectUsageError`` when a field of a built event-sourced element changes outside an ``@apply`` handler.

    The rule covers an event-sourced aggregate and its entities. A write passes
    inside an ``@apply`` handler of the aggregate that holds the element, and
    when an association writes the field as the element's link to its parent.
    Callers pass a built element and run it before any other check, so the
    field keeps its value.
    """
    if is_linking_child(element, field_name):
        return
    if _applying_to(element) or not _in_event_sourced_cluster(type(element)):
        return
    element_cls = type(element)
    spec = getattr(element_cls, "__protean_field_meta__", {}).get(field_name)
    kind = "a time field" if spec is not None and spec.time_role else "a field"
    aggregate = getattr(element_cls.meta_, "aggregate_cluster", None)
    owner = (
        "an event-sourced aggregate"
        if aggregate in (None, element_cls)
        else f"an entity of the event-sourced aggregate `{aggregate.__name__}`"
    )
    raise IncorrectUsageError(
        f"`{element_cls.__name__}.{field_name}` is {kind} of {owner}, so only "
        f"an `@apply` method may change it. Raise an event and change the field "
        f"in the event's `@apply` method."
    )


def _stamp_save_roles(element: Any, run: _ApplyRun, keep: str | None = None) -> None:
    """Set the ``on="save"`` fields of ``element`` other than ``keep`` to the run's event time, once per run."""
    if id(element) in run.stamped:
        return
    run.stamped[id(element)] = element
    if run.time is None:
        return
    # A direct ``__dict__`` write skips the write checks. The ``atomic_change`` block
    # around the handler restores ``__dict__`` when a check fails.
    for name in time_role_fields(type(element), "save"):
        if name != keep:
            element.__dict__[name] = run.time


def _note_apply_assignment(element: Any, field_name: str) -> None:
    """Move a child's ``on="save"`` fields to the event time after an ``@apply`` handler assigns one of its fields.

    The handler's own assignment to an ``on="save"`` field wins, before or
    after it assigns another field. A rejected assignment changes no time.
    The aggregate takes its times before the handler runs, so it is left out.
    """
    run = _apply_run.get()
    if run is None or element is applying_aggregate.get() or not _applying_to(element):
        return
    spec = getattr(type(element), "__protean_field_meta__", {}).get(field_name)
    role = spec.time_role if spec is not None else None
    if role == "save":
        _stamp_save_roles(element, run, keep=field_name)
    elif role is None:
        _stamp_save_roles(element, run)


def unset_time_roles(entity_cls: type, values: Mapping[str, Any]) -> list[str]:
    """Return the time-role fields of ``entity_cls`` that hold no value in its data ``values`` or in a child's data below it.

    A child's field is named by its path from ``entity_cls``, such as
    ``items.added_at``. The check reads the data only, so it runs before any
    constructor or invariant can read a missing time.
    """
    unset = [name for name in time_role_fields(entity_cls) if values.get(name) is None]
    for name, descriptor in association_fields(entity_cls).items():
        loaded = values.get(name)
        child_cls = cast(Association, descriptor).to_cls
        for child in loaded if isinstance(loaded, list) else [loaded]:
            if isinstance(child, Mapping) and isinstance(child_cls, type):
                unset.extend(
                    f"{name}.{path}" for path in unset_time_roles(child_cls, child)
                )
    return list(dict.fromkeys(unset))


def _loaded_children(entity: Entity) -> Iterator[Entity]:
    """Yield each child entity that ``entity`` holds in memory."""
    for descriptor in association_fields(entity).values():
        value = cast(Association, descriptor).get_cached_value(entity, None)
        for child in value if isinstance(value, list) else [value]:
            if child is not None:
                yield child


def refuse_moving_child(child: Entity, parent: Entity) -> None:
    """Raise ``IncorrectUsageError`` when an aggregate that does not hold ``parent`` holds ``child``.

    A child already under the root of ``parent`` passes. A child with no root
    passes when every loaded child below it does. Aggregates are compared as
    objects, so two loaded copies of one aggregate count as two. A child removed
    from its aggregate still counts as held by it. A ``parent`` that no aggregate
    holds yet takes only children with no root.
    """
    owner = child._root
    if owner is not None and owner is parent._root:
        return
    if owner is None:
        # A shallow copy has no root, and the children it shares keep theirs.
        for grandchild in _loaded_children(child):
            refuse_moving_child(grandchild, parent)
        return
    name = type(child).__name__
    aggregate = type(owner).__name__
    if not _in_event_sourced_cluster(type(child)):
        raise IncorrectUsageError(
            f"This `{name}` belongs to an aggregate object (`{aggregate}`), so it "
            f"can only be linked under a parent in that object. A removed child "
            f"still belongs to it. To move the child inside that object, remove it "
            f"from its old parent, and add the new parent to the object before the "
            f"child. For another object, build a new `{name}` from the values of "
            f"this one, and leave out its identity."
        )
    raise IncorrectUsageError(
        f"This `{name}` belongs to an `{aggregate}`, so it can only be linked "
        f"under a parent in that `{aggregate}`. In the `@apply` method, add "
        f"the new parent to the aggregate first, or build a new `{name}` from "
        f"the event's data."
    )


def _applying_to(element: Any, root: Any = None) -> bool:
    """Return whether an ``@apply`` handler of the aggregate holding ``element`` runs.

    ``root`` is the root given to a constructor that failed before ``element``
    could store it.
    """
    aggregate = applying_aggregate.get()
    if aggregate is None:
        return False
    if element is aggregate:
        return True
    if root is None:
        root = getattr(element, "_root", None)
    if root is not None:
        return root is aggregate
    cluster = getattr(getattr(type(element), "meta_", None), "aggregate_cluster", None)
    return cluster is not None and cluster is type(aggregate)


def check_status_assignment(
    element: Any, field_name: str, current_value: Any, new_value: Any
) -> None:
    """Raise ``ValidationError`` when the transition map of ``field_name`` forbids ``new_value``.

    ``element`` is the instance that holds the field. A field with no map, or
    with no value yet, accepts any value. The field's ``transitions`` text
    replaces each default message.
    """
    field_obj = getattr(type(element), _FIELDS, {}).get(field_name)
    if not isinstance(field_obj, ResolvedField) or field_obj.transitions is None:
        return
    transitions = field_obj.transitions

    # An Enum member whose value is ``None`` is a set state, so the check reads
    # the field before unwrapping the member.
    if current_value is None:
        return

    target = new_value.value if isinstance(new_value, Enum) else new_value
    current = current_value.value if isinstance(current_value, Enum) else current_value
    text = field_text(type(element), field_name, "transitions")

    if current not in transitions:
        raise ValidationError(
            {
                field_name: [
                    text
                    if text is not None
                    else (
                        f"Invalid status transition from '{current}'. "
                        f"'{current}' is a terminal state with no allowed transitions"
                    )
                ]
            }
        )

    allowed = transitions[current]
    if target not in allowed:
        if text is not None:
            msg = text
        elif current == target:
            msg = (
                f"Re-entry into '{current}' is not allowed. "
                f"If this operation should be idempotent, "
                f"add '{current}' to its own target list in transitions"
            )
        else:
            allowed_str = ", ".join(str(state) for state in allowed)
            msg = (
                f"Invalid status transition from '{current}' to '{target}'. "
                f"Allowed transitions: {allowed_str}"
            )
        raise ValidationError({field_name: [msg]})

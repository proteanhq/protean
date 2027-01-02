"""The `DAO` service, which builds entity operations on an adapter's `DAOPort`."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, cast, override

from protean._deprecation import deprecated_from_registry
from protean.core.aggregate import Aggregate
from protean.core.database_model import value_object_from_columns
from protean.core.entity import (
    Entity,
    _EntitySnapshot,
    _EventMark,
    _post_invariants_off,
    _restore_entities,
    _snapshot_entity,
    _snapshot_entity_trees,
    _WriteUndo,
    raise_post_invariants,
    rebuild_without_invariants,
)
from protean.core.projection import Projection
from protean.core.queryset import QuerySet, ResultSet
from protean.exceptions import ConfigurationError
from protean.fields.association import _loaded_children
from protean.fields.embedded import _ShadowField
from protean.fields.tracked import bind
from protean.infra import dao_read, dao_tracking, dao_write
from protean.infra.name_translation import QueryName, QueryNames, query_names
from protean.port.dao import (
    _FLAG_PORTS,
    BoundedDeletePort,
    ClaimCandidatesPort,
    DAOPort,
    HoldBack,
    NativeClaimPort,
)
from protean.port.database import DatabaseCapabilities, DatabaseModelPort
from protean.utils import DomainObjects
from protean.utils.globals import current_uow
from protean.utils.query import Q
from protean.utils.reflection import (
    association_fields,
    id_field,
    reference_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.fields.association import Association, _Reference
    from protean.infra.database import Database
    from protean.port.database import SessionProtocol

# Kept under SQLite's default limit of 999 bound parameters per statement.
_DELETE_IN_CHUNK_SIZE = 900


def _uses_adapter_operation(dao: DAO, flag: DatabaseCapabilities) -> bool:
    return flag in dao.provider.capabilities


def _check_flag_ports(provider: Database, adapter: DAOPort) -> None:
    """Raise unless ``adapter`` has the port members that ``provider``'s flags need.

    An adapter may implement a port whose flag its provider does not declare.

    Raises:
        ConfigurationError: The provider declares a flag in ``_FLAG_PORTS``, and
            the adapter's class does not subclass that flag's port. Or the
            provider declares ``NATIVE_CLAIM`` with transactions, and the class
            does not override ``claim_savepoint``.
    """
    capabilities = provider.capabilities
    for flag, port in _FLAG_PORTS.items():
        # The ports are not ``runtime_checkable``, so check the MRO.
        if flag in capabilities and port not in type(adapter).__mro__:
            raise ConfigurationError(
                f"Provider `{provider.name}` declares `{flag.name}`, but DAO "
                f"class `{type(adapter).__name__}` does not subclass "
                f"`{port.__name__}`"
            )
    _check_claim_savepoint(provider, adapter)


def _check_claim_savepoint(provider: Database, adapter: DAOPort) -> None:
    capabilities = provider.capabilities
    with_transactions = capabilities & (
        DatabaseCapabilities.TRANSACTIONS | DatabaseCapabilities.SIMULATED_TRANSACTIONS
    )
    if DatabaseCapabilities.NATIVE_CLAIM not in capabilities or not with_transactions:
        return
    adapter_cls = cast(type[NativeClaimPort], type(adapter))
    # Without a savepoint, a rollback leaves a claimed aggregate at the claimed
    # version, while its row goes back to the earlier one.
    if adapter_cls.claim_savepoint is NativeClaimPort.claim_savepoint:
        raise ConfigurationError(
            f"Provider `{provider.name}` declares `NATIVE_CLAIM` with "
            f"transactions, but DAO class `{adapter_cls.__name__}` does not "
            f"override `claim_savepoint()`"
        )


def _order_keys(order_by: str | Sequence[str] | None) -> tuple[str, ...]:
    if not order_by:
        return ()
    if isinstance(order_by, str):
        return (order_by,)
    return tuple(order_by)


def _lookup(key: str, value: Any) -> Q:
    kwargs: dict[str, Any] = {key: value}
    return Q(**kwargs)


def _earlier_than(
    entity: Any,
    order: Sequence[str],
    read: Callable[[Any, str], Any] = getattr,
) -> Q:
    """Return a ``Q`` for rows that sort before ``entity`` on ``order``, NULL last.

    Each key in ``order`` sorts ascending. ``read`` returns the value ``entity``
    holds under a key. The ``Q`` holds ``entity``'s values,
    so every adapter can run it. A NULL never matches ``<``, so a row with NULL
    in a key never sorts before a row with a value there.
    """
    earlier = Q()
    equal_so_far = Q()
    for key in order:
        value = read(entity, key)
        if value is None:
            before = _lookup(f"{key}__isnull", False)
            same = _lookup(f"{key}__isnull", True)
        else:
            before = _lookup(f"{key}__lt", value)
            same = _lookup(key, value)
        earlier = earlier | (equal_so_far & before)
        equal_so_far = equal_so_far & same
    return earlier


def _claimed_fields(names: QueryNames, entity: Any, values: Mapping[str, Any]) -> Any:
    """Return a new entity that holds the fields of ``entity`` after ``values`` is written.

    ``values`` is keyed by domain name. The new entity holds no child of
    ``entity``, so its invariants have not run. ``entity`` stays unchanged.

    Raises:
        ValidationError: A field or a value object refuses its new value.
    """

    def value_of(name: QueryName) -> Any:
        return values[name.key] if name.key in values else name.value_of(entity)

    def read(path: str) -> Any:
        return value_of(names.resolve(path))

    loaded = {
        name.python_name: value_of(name)
        for name in names.names.values()
        if not name.is_path and not name.field.computed
    }
    for field_name, field_obj in value_object_fields(type(entity)).items():
        if not field_obj.computed:
            loaded[field_name] = value_object_from_columns(field_obj, read)
    return rebuild_without_invariants(type(entity), loaded)


def _apply_values(
    names: QueryNames, entity: Any, copy: Any, values: Mapping[str, Any]
) -> None:
    """Give ``entity`` the fields of ``copy`` that ``values``, keyed by domain name, changes.

    ``copy`` already passed every field check, so this writes past the checks of
    an assignment. PostgreSQL's native claim runs none of those checks either.
    """
    changed = dict.fromkeys(
        cast(_ShadowField, name.field).owner.field_name
        if name.is_path
        else name.python_name
        for name in map(names.resolve, values)
    )
    # A reference reads its parent through any of its links, so its links are
    # compared once every value is written.
    links = [
        (reference, reference.link_identifiers(entity))
        for reference in cast(
            "Iterable[_Reference]", reference_fields(type(entity)).values()
        )
    ]
    for field_name in changed:
        if field_name in copy.__dict__:
            entity.__dict__[field_name] = bind(
                copy.__dict__[field_name], entity, field_name
            )
        else:
            entity.__dict__.pop(field_name, None)
    for reference, before in links:
        reference.drop_parent_if_moved(entity, before)
    entity.state_._mark_changed()


def _materialized(value: Any, items_as: type = list) -> Any:
    """Return ``value`` with each iterator in it, at any depth, read into an ``items_as``.

    A value that holds no iterator comes back as the same object.
    """
    if isinstance(value, Iterator):
        return items_as(_materialized(item, items_as) for item in value)
    if isinstance(value, Mapping):
        read = {key: _materialized(item, items_as) for key, item in value.items()}
        return read if any(read[key] is not value[key] for key in read) else value
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Collection):
        return value
    is_set = isinstance(value, (set, frozenset))
    items = list(value)
    # A set refuses a list as an item.
    read_items = [_materialized(item, tuple if is_set else items_as) for item in items]
    if all(new is old for new, old in zip(read_items, items, strict=True)):
        return value
    if is_set:
        return frozenset(read_items)
    return tuple(read_items) if isinstance(value, tuple) else items_as(read_items)


def _try_claim(
    dao: DAO,
    id_name: str,
    criteria: Q,
    claim_fields: dict[str, Any],
    entity: Any,
) -> bool:
    """Claim ``entity``'s row and return whether the claim succeeded.

    On success, ``entity`` takes ``claim_fields``. On an aggregate, the claim
    also advances the row's ``_version`` by one, and ``entity`` carries the new
    version. A lost claim leaves an aggregate or entity unchanged. A projection
    can keep ``claim_fields``, and no caller holds that instance.

    Raises:
        ValidationError: The entity refuses the claimed state. The row and
            ``entity`` stay unchanged.
    """
    # Re-assert the eligibility criteria in the update so a row claimed
    # by another worker between the read and this write is skipped.
    guard = Q(**{id_name: getattr(entity, id_name)}) & criteria
    values = claim_fields
    versioned = dao.entity_cls.element_type == DomainObjects.AGGREGATE
    if versioned:
        guard &= Q(_version=entity._version)
        values = {**claim_fields, "_version": entity._version + 1}
    # The copy takes the stored form, which is what a load reads.
    copy = _claimed_fields(
        dao.query_names, entity, dao.query._stored_form_values(values)
    )
    # A refusal after the write would leave a row that no longer loads. The
    # invariants run on ``entity`` itself, because inside a Unit of Work its
    # children can hold changes that the store does not have.
    undo = _WriteUndo(entity)
    undo.add(_snapshot_entity_trees([entity]))
    with undo.on_failure():
        _apply_values(dao.query_names, entity, copy, claim_fields)
        if isinstance(entity, Entity):
            raise_post_invariants(entity)
        # The portable claim already holds ``claim_lock()``, so the write must
        # not take it again: a custom adapter's lock need not be reentrant.
        claimed = dao._update_all_unlocked(guard, values) > 0
    if not claimed:
        undo.undo()
        return False
    if versioned:
        _keep_version_for_rollback(dao, entity, entity._next_version - 1)
        # The next save of ``entity`` expects the claimed version.
        entity._version += 1
        entity._next_version = entity._version + 1
    return True


def _keep_version_for_rollback(dao: DAO, aggregate: Any, version: int) -> None:
    """Let a rollback of the Unit of Work put ``aggregate`` back at ``version``."""
    if not dao.is_standalone:
        current_uow._state_undo.record_version(dao.provider.name, aggregate, version)


def _claim_held_back(
    dao: DAO,
    criteria: Q,
    limit: int,
    order_by: Sequence[str],
    hold_back: HoldBack,
    try_claim: Callable[[Any], bool],
    read_page: Callable[[Q, int, int, Sequence[str]], list[Any]],
) -> list[Entity]:
    """Claim up to ``limit`` rows page by page, skipping the rows ``hold_back`` holds.

    This call skips a grouped row while an earlier holding row of its group is
    unclaimed.
    """
    claimed: list[Entity] = []
    # A row is claimed only after every earlier holding row of its group
    # is, so the rows a group has claimed here all sort before any of its
    # rows still to be checked.
    claimed_in_group: Counter[tuple[Any, ...]] = Counter()
    lanes: tuple[Q, ...] = hold_back.lanes or (Q(),)
    rows_read = 0
    # Pages are read until ``limit`` rows are claimed, so held rows never use
    # up the batch. Claimed rows stop matching ``criteria``, so the next page's
    # offset moves back by the rows claimed. A cap on pages would let a held
    # group fill every batch and starve the other groups. The portable page
    # read returns held rows too, so a large held backlog costs one page read
    # per ``limit`` held rows on every call.
    while len(claimed) < limit:
        page = read_page(criteria, limit, rows_read - len(claimed), order_by)
        if not page:
            break
        rows_read += len(page)

        for entity in page:
            if len(claimed) >= limit:
                break
            if _try_claim_in_group(
                dao, entity, hold_back, lanes, claimed_in_group, try_claim
            ):
                claimed.append(entity)

    return claimed


def _try_claim_in_group(
    dao: DAO,
    entity: Any,
    hold_back: HoldBack,
    lanes: tuple[Q, ...],
    claimed_in_group: Counter[tuple[Any, ...]],
    try_claim: Callable[[Any], bool],
) -> bool:
    """Claim ``entity`` unless an earlier holding row of its group is unclaimed.

    A successful claim of a grouped row adds one to its group's count in
    ``claimed_in_group``.
    """
    lane_index = hold_back.lane_of(entity)
    if lane_index is None:
        return try_claim(entity)

    def read(entity: Any, key: str) -> Any:
        return dao.query_names.resolve(key).value_of(entity)

    same_group: dict[str, Any] = {
        name: read(entity, name) for name in hold_back.group_by
    }
    group = (*same_group.values(), lane_index)
    earlier = (
        Q(**same_group)
        & hold_back.applies
        & lanes[lane_index]
        & hold_back.holds
        & _earlier_than(entity, hold_back.order, read)
    )
    # The rows this call claimed in the group are all earlier than
    # this row and still hold, so a larger count means an earlier
    # row this call did not claim. One count per row binds the same
    # parameters however large the batch is.
    held = dao.count(earlier) > claimed_in_group[group]
    if held or not try_claim(entity):
        return False

    claimed_in_group[group] += 1
    return True


def _read_claim_candidates(
    dao: DAO, criteria: Q, limit: int, offset: int, order_by: Sequence[str]
) -> list[Any]:
    candidate_qs = dao.query.filter(criteria)
    if order_by:
        candidate_qs = candidate_qs.order_by(list(order_by))
    return list(candidate_qs.offset(offset).limit(limit).all(with_total=False).items)


def _claim_page_reader(
    dao: DAO, hold_back: HoldBack
) -> Callable[[Q, int, int, Sequence[str]], list[Any]]:
    if _uses_adapter_operation(dao, DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES):
        return partial(_read_filtered_claim_candidates, dao, hold_back)
    return partial(_read_claim_candidates, dao)


def _read_filtered_claim_candidates(
    dao: DAO,
    hold_back: HoldBack,
    criteria: Q,
    limit: int,
    offset: int,
    order_by: Sequence[str],
) -> list[Any]:
    """Return one page of claim candidates from the adapter.

    The adapter omits the rows that ``hold_back`` holds. Inside a Unit of Work,
    each aggregate is the instance the Unit of Work tracks.
    """
    adapter = cast(ClaimCandidatesPort, dao._adapter)
    names = dao.query_names
    with dao.session_scope() as session:
        candidates = adapter.claim_candidates(
            session,
            dao._stored_criteria(criteria),
            limit,
            offset,
            names.stored_sort_keys(order_by),
            names.stored_hold_back(hold_back),
        )
    # Tracking reads each aggregate's event position from the event store. The
    # outbox claims outside a Unit of Work on every poll, so it skips that read.
    if dao.is_standalone:
        return candidates
    return [dao.track(candidate) for candidate in candidates]


def _entity_id_name(dao: DAO) -> str:
    entity_id_field = id_field(dao.entity_cls)
    assert entity_id_field is not None, (
        f"`{dao.entity_cls.__name__}` does not have an identity field"
    )
    assert entity_id_field.field_name is not None
    return entity_id_field.field_name


def _tree_with_removed_children(aggregate: Aggregate) -> list[Entity]:
    """Return ``aggregate`` and every loaded entity below it, each once.

    The children removed or replaced since the last save count too, with the
    entities below them. The walk never loads from the database.
    """
    seen: dict[int, Entity] = {}
    pending: list[Entity] = [aggregate]
    while pending:
        entity = pending.pop()
        if id(entity) in seen:
            continue
        seen[id(entity)] = entity
        for association in association_fields(entity).values():
            pending.extend(_loaded_children(cast("Association", association), entity))
    return list(seen.values())


class _HeldBefore(NamedTuple):
    """The state of an aggregate the Unit of Work holds, from before a claim."""

    aggregate: Aggregate
    snapshots: list[_EntitySnapshot]
    # The ``fact_event_due`` and ``last_save`` of each entity in ``snapshots``,
    # which a snapshot leaves out.
    save_marks: list[tuple[bool, int]]
    version: int
    next_version: int
    event_mark: _EventMark

    @classmethod
    def capture(cls, aggregate: Aggregate) -> _HeldBefore:
        # The next save deletes a child removed before the claim, unless the child
        # is marked destroyed. An invariant's save sets that mark.
        snapshots = [
            _snapshot_entity(entity)
            for entity in _tree_with_removed_children(aggregate)
        ]
        states = [snapshot.entity.state_ for snapshot in snapshots]
        return cls(
            aggregate,
            snapshots,
            [(state.fact_event_due, state.last_save) for state in states],
            aggregate._version,
            aggregate._next_version,
            aggregate._event_mark(),
        )

    def restore(self) -> None:
        # ``_restore_entities`` marks an entity with a higher save number as changed,
        # and the savepoint undid that save, so the number goes back first.
        for snapshot, save_mark in zip(self.snapshots, self.save_marks, strict=True):
            state = snapshot.entity.state_
            state.fact_event_due, state.last_save = save_mark
        _restore_entities(self.snapshots)
        # The savepoint undoes a save that an invariant made, so every event
        # raised since the mark goes.
        self.aggregate._rewind_events(self.event_mark)
        self.aggregate._version = self.version
        self.aggregate._next_version = self.next_version


@contextmanager
def _undo_written_on_failure(provider_name: str) -> Iterator[None]:
    """Restore each held aggregate of ``provider_name`` that the block saved or claimed when it raises.

    Every other object that the block saved on ``provider_name`` goes back as a
    rollback of the Unit of Work puts it back. The records that the Unit of Work
    keeps for its own rollback go back too.
    """
    undo = current_uow._state_undo
    written = current_uow._written_aggregates[provider_name]
    start = len(written)
    # An invariant changes an aggregate before it saves it, so the state is
    # captured before any invariant runs.
    before = [
        _HeldBefore.capture(aggregate)
        for aggregate in current_uow._identity_map[provider_name].values()
    ]
    mark = undo.mark()
    try:
        yield
    except BaseException:
        ids = {id(aggregate) for aggregate in written[start:]}
        # An enclosing claim must not count these undone writes as its own.
        del written[start:]
        undone = [held for held in before if id(held.aggregate) in ids]
        restored = {
            id(snapshot.entity) for held in undone for snapshot in held.snapshots
        }
        undo.return_to(mark, provider_name, restored)
        for held in undone:
            held.restore()
        raise


def _held_versions_match(dao: DAO) -> Q:
    """Return a ``Q`` that leaves out each held aggregate's row at another version.

    A row whose aggregate the Unit of Work does not hold matches.
    """
    id_name = _entity_id_name(dao)
    held = current_uow._tracked_instances(cast("type[Aggregate]", dao.entity_cls))
    return Q(
        *(
            ~_lookup(id_name, getattr(aggregate, id_name))
            | Q(_version=aggregate._version)
            for aggregate in held
        )
    )


def _take_claim(
    dao: DAO,
    loaded: Aggregate,
    claim_fields: Mapping[str, Any],
) -> Aggregate:
    """Return the instance the Unit of Work holds for the claimed row ``loaded``.

    A held aggregate takes ``claim_fields`` and the claimed version, and the Unit
    of Work lists it as written. The Unit of Work tracks ``loaded`` when it holds
    no instance of the aggregate. The post invariants have not run.

    Raises:
        ValidationError: A value object of the held aggregate refuses its new
            value.
    """
    held = dao.tracked_instance(loaded)
    if held is None:
        # The claim added one to the version of the row.
        _keep_version_for_rollback(dao, loaded, loaded._version - 1)
        return cast(Aggregate, dao.track(loaded))
    current_uow._written_aggregates[dao.provider.name].append(held)
    _keep_version_for_rollback(dao, held, held._next_version - 1)
    # The copy comes from ``held``. ``loaded`` misses the unsaved attributes of
    # a value object that the claim writes in part.
    copy = _claimed_fields(
        dao.query_names, held, dao.query._stored_form_values(claim_fields)
    )
    _apply_values(dao.query_names, held, copy, claim_fields)
    held._version = loaded._version
    held._next_version = loaded._version + 1
    return held


def _claim_in_savepoint(
    dao: DAO,
    savepoint: AbstractContextManager[object],
    run_claim: Callable[[Q], list[Any]],
    stored_criteria: Q,
    claim_fields: Mapping[str, Any],
) -> list[Any]:
    """Run a native claim inside ``savepoint`` and return the Unit of Work's instances.

    ``claim_fields`` is keyed by domain name and holds no iterator. The Unit of
    Work tracks each aggregate that the claim loads first.

    Raises:
        ValidationError: An instance refuses ``claim_fields``. No row is
            claimed. Each held aggregate of the claim's database that the claim
            took, or that an invariant saved, is as it was before. The Unit of
            Work tracks no aggregate of that database that it did not hold
            before.
    """
    with (
        current_uow._undo_tracking_on_failure(dao.provider.name),
        _undo_written_on_failure(dao.provider.name),
        savepoint,
    ):
        if dao.entity_cls.element_type != DomainObjects.AGGREGATE:
            # An invariant of a value object can save an aggregate while the claim
            # builds its rows.
            return run_claim(stored_criteria)

        guarded = stored_criteria & dao._stored_criteria(_held_versions_match(dao))
        with _post_invariants_off(dao.entity_cls):
            rows = run_claim(guarded)
        claimed = [_take_claim(dao, row, claim_fields) for row in rows]
        # An invariant can load any of these aggregates, so the invariants run
        # once the Unit of Work holds every claimed instance.
        for aggregate in claimed:
            raise_post_invariants(aggregate)
    return claimed


def portable_claim(
    dao: DAO,
    criteria: Q,
    claim_fields: Mapping[str, Any],
    limit: int,
    order_by: Sequence[str] = (),
    hold_back: HoldBack | None = None,
) -> list[Entity]:
    """Claim rows on any adapter, with the promises :meth:`DAO.claim` states.

    The function reads candidates, then claims each one with a guarded update
    that checks ``criteria`` again. An ungrouped claim costs ``1 + N`` round
    trips. A claim with ``hold_back`` also counts the earlier rows of each
    grouped candidate. It may read more than one page of candidates. The claim
    runs inside the adapter's ``claim_lock()``.

    Raises:
        ValidationError: A row's entity refuses ``claim_fields``. That row is
            unchanged, and the rows claimed before it stay claimed.
    """
    if limit <= 0:
        return []

    order_by = _order_keys(order_by)
    id_name = _entity_id_name(dao)
    # Each claimed row and each returned entity reads the values again, and an
    # iterator gives its items once.
    values = {name: _materialized(value) for name, value in claim_fields.items()}
    try_claim = partial(_try_claim, dao, id_name, criteria, values)

    with dao._adapter.claim_lock():
        if hold_back is None:
            candidates = _read_claim_candidates(dao, criteria, limit, 0, order_by)
            return [entity for entity in candidates if try_claim(entity)]

        read_page = _claim_page_reader(dao, hold_back)
        return _claim_held_back(
            dao, criteria, limit, order_by, hold_back, try_claim, read_page
        )


def portable_delete_top(
    dao: DAO, criteria: Q, limit: int, order_by: str | None = None
) -> int:
    """Delete rows on any adapter, with the promises :meth:`DAO.delete_top` states.

    The delete runs inside the adapter's ``claim_lock()``.
    """
    if limit <= 0:
        return 0

    id_name = _entity_id_name(dao)

    with dao._adapter.claim_lock():
        # Selecting only the identifier leaves blob columns unread.
        candidate_qs = dao.query.filter(criteria)
        if order_by:
            candidate_qs = candidate_qs.order_by(order_by)
        records = candidate_qs.only(id_name).limit(limit).all(with_total=False).items

        # ``limit`` can exceed a backend's limit on bound parameters, so each
        # ``IN (...)`` clause holds one chunk of identifiers.
        ids = [getattr(record, id_name) for record in records]
        deleted = 0
        for start in range(0, len(ids), _DELETE_IN_CHUNK_SIZE):
            chunk = ids[start : start + _DELETE_IN_CHUNK_SIZE]
            chunk_filter: dict[str, Any] = {f"{id_name}__in": chunk}
            deleted += dao.delete_all(Q(**chunk_filter))
        return deleted


class DAO:
    """Entity operations on one entity class's rows, built on an adapter's `DAOPort`.

    Each lifecycle method converts between entities and models, checks
    versions, tracks the Unit of Work, and calls the adapter in the session
    :meth:`session_scope` picks.

    Attributes:
        schema_name: The table, index or store key that holds the entity's rows.
        query: An empty `QuerySet` over the entity class, which a caller filters.

    Args:
        domain: The domain this DAO belongs to.
        provider: The database provider the adapter belongs to. It supplies
            standalone sessions and ends them.
        adapter: The adapter's DAO for the entity class.

    Raises:
        ConfigurationError: ``provider`` declares a flag in
            ``DatabaseCapabilities`` whose port ``adapter``'s class does not
            subclass. Or ``provider`` declares ``NATIVE_CLAIM`` with
            ``TRANSACTIONS`` or ``SIMULATED_TRANSACTIONS``, and the class does
            not override ``NativeClaimPort.claim_savepoint``.
    """

    def __init__(self, domain: Domain, provider: Database, adapter: DAOPort) -> None:
        _check_flag_ports(provider, adapter)

        self.domain = domain
        self.provider = provider
        self._adapter = adapter
        self.entity_cls: type[Entity | Projection] = adapter.entity_cls
        self.database_model_cls: type[DatabaseModelPort] = adapter.database_model_cls
        self.schema_name: str = adapter.schema_name
        self.query = QuerySet(self, domain, self.entity_cls)
        self._outside_uow = False

    @override
    def __repr__(self) -> str:
        return f"DAO <{self.entity_cls.__name__}> over {self._adapter!r}"

    @property
    def query_names(self) -> QueryNames:
        """The domain names a query can use, and the stored name of each."""
        return query_names(self.database_model_cls)

    def _stored_criteria(self, criteria: Q) -> Q:
        """Return ``criteria`` with the names and values the adapter stores."""
        return self.query_names.stored_criteria(self.query._stored_form_q(criteria))

    @property
    def is_standalone(self) -> bool:
        """Whether this DAO commits, rolls back and closes its own sessions.

        A DAO does so when no Unit of Work is active, or when it came from
        :meth:`outside_uow`.
        """
        return not current_uow or self._outside_uow

    @contextmanager
    def session_scope(self) -> Iterator[SessionProtocol]:
        """Yield the session an operation runs in, and end it when standalone.

        Inside a Unit of Work, unless this DAO came from :meth:`outside_uow`,
        it yields the Unit of Work's session for the provider and ends
        nothing: the Unit of Work commits or rolls it back.

        Otherwise it yields a new session from the provider. When the block
        exits normally, it commits the session through the provider. When the
        block or the commit raises an ``Exception``, it rolls the session back
        through the provider and re-raises. It always closes the
        session.

        Raises:
            TransactionError: The Unit of Work started in another domain than
                this DAO's.
        """
        if not self.is_standalone:
            yield current_uow.get_session(self.provider.name, domain=self.domain)
            return

        session = self.provider._new_session()
        try:
            yield session
            self.provider._commit(session)
        except Exception:  # any failure rolls back, then re-raises
            self.provider._rollback(session)
            raise
        finally:
            session.close()

    @contextmanager
    def _write_scope(self) -> Iterator[SessionProtocol]:
        """Yield the session a write runs in, as :meth:`session_scope` does.

        Inside a Unit of Work, unless this DAO came from :meth:`outside_uow`,
        the Unit of Work records the write's provider and entity class. It
        records the write before the write runs, so a write that changes no
        row still counts, such as an insert-if-absent that finds the row
        already stored.

        Raises:
            TransactionError: The Unit of Work started in another domain than
                this DAO's. It records no write.
        """
        if not self.is_standalone:
            current_uow._reject_work_of(self.domain)
            current_uow._record_write(self.provider.name, self.entity_cls)
        with self.session_scope() as session:
            yield session

    def flush(self) -> None:
        """Run the session's pending writes inside its transaction, without committing.

        A caller flushes to write a parent row before the child rows that
        reference it. On the memory provider, the flush runs the checks of the
        Unit of Work's flush before commit and takes no hold of the provider
        lock.

        Raises:
            ExpectedVersionError: The flush hit an optimistic-concurrency
                conflict.
        """
        with self.session_scope() as session:
            self.provider._flush_early(session)

    def track(self, entity: Entity) -> Entity:
        """Return the instance that a load by this DAO returns for ``entity``.

        The instance is the aggregate the active Unit of Work already tracks, or
        ``entity`` itself. Inside a Unit of Work, the DAO registers an aggregate
        in it. Any other entity comes back unchanged.
        """
        return dao_tracking.track(self, entity)

    def tracked_instance(self, entity: Entity) -> Aggregate | None:
        """Return the Unit of Work's tracked instance of ``entity``'s aggregate.

        Returns ``None`` when this DAO works outside a Unit of Work, or the Unit
        of Work tracks no instance of the aggregate.
        """
        return dao_tracking.tracked_instance(self, entity)

    def outside_uow(self) -> DAO:
        """Return a new DAO that works outside any active Unit of Work.

        The new DAO uses the same provider and adapter. Each of its operations
        runs in its own session, which it commits and closes. The operations of
        this DAO still join the active Unit of Work.
        """
        standalone = DAO(self.domain, self.provider, self._adapter)
        standalone._outside_uow = True
        return standalone

    def fetch(
        self,
        criteria: Q,
        *,
        offset: int = 0,
        limit: int = 10,
        order_by: Sequence[str] = (),
        with_total: bool = True,
        fields: list[str] | None = None,
    ) -> ResultSet:
        """Return one page of the entities that match ``criteria``.

        The read runs in the session :meth:`session_scope` picks. The DAO marks
        each entity retrieved. Inside a Unit of Work, the DAO tracks each
        aggregate in it, or returns the instance the Unit of Work already
        tracks. With ``fields`` set, ``items`` holds read-only ``Record``
        objects with those fields, and the DAO tracks nothing. An empty
        ``fields`` selects nothing and returns full entities. When
        ``with_total`` is ``False``, the adapter need not compute ``total``.

        Raises:
            KeyError: ``criteria``, ``order_by`` or ``fields`` names something
                other than a stored attribute by its domain name.
        """
        return dao_read.fetch(
            self,
            self._stored_criteria(criteria),
            offset=offset,
            limit=limit,
            order_by=order_by,
            with_total=with_total,
            fields=fields,
        )

    def count(self, criteria: Q) -> int:
        """Return the number of rows that match ``criteria``."""
        return dao_read.count(self, self._stored_criteria(criteria))

    def raw(self, query: Any, data: Any = None) -> ResultSet:
        """Run ``query`` through the adapter's ``raw`` and return the entities.

        The DAO tracks the entities in the Unit of Work as :meth:`fetch` does.

        Raises:
            IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
            NotSupportedError: The provider does not declare ``RAW_QUERIES``, or
                the adapter cannot bind ``data`` and ``data`` is not empty.
        """
        return dao_read.raw(self, query, data)

    def has_table(self) -> bool:
        """Return whether the adapter's table, collection or index exists."""
        return self._adapter.has_table()

    def update_all(self, criteria: Q, values: Mapping[str, Any]) -> int:
        """Write ``values`` to every row that matches ``criteria``.

        .. warning::

            This is an **internal framework method** reserved for
            infrastructure needs (outbox, projection rebuilds). It bypasses
            domain validation, invariants, and the Unit of Work's tracking.
            Do not call it from domain-level code.

        The match and the write run inside the adapter's ``claim_lock()``.
        On the memory provider, no claim commits between them when this
        method is called outside a Unit of Work. Inside a Unit of Work, the
        write commits with the Unit of Work, after the lock is released. On
        the memory provider, the flush or commit then raises
        :class:`~protean.exceptions.ExpectedVersionError` when another session
        changed or deleted a written row in the meantime.

        Returns:
            The number of rows that matched ``criteria``. The Elasticsearch
            adapter returns ``0`` when ``values`` is empty.
        """
        with self._adapter.claim_lock():
            return self._update_all_unlocked(criteria, values)

    def _update_all_unlocked(self, criteria: Q, values: Mapping[str, Any]) -> int:
        """Write ``values`` to every row that matches ``criteria``.

        The caller already holds the adapter's ``claim_lock()``.
        """
        # The adapter compares and writes the stored form, as a filter and a
        # save do.
        criteria = self._stored_criteria(criteria)
        values = self.query_names.stored_values(self.query._stored_form_values(values))
        with self._write_scope() as session:
            return self._adapter.update_all(session, criteria, values)

    def delete_all(self, criteria: Q | None = None) -> int:
        """Delete every row that matches ``criteria``, or every row when it is ``None``.

        .. warning::

            This is an **internal framework method** reserved for
            infrastructure needs (outbox, projection rebuilds, table cleanup).
            It bypasses domain validation, invariants, and the Unit of Work's
            tracking. Do not call it from domain-level code.

        Returns:
            The number of rows that matched ``criteria``.

        Raises:
            Exception: The adapter's error, logged and re-raised.
        """
        if criteria is not None:
            criteria = self._stored_criteria(criteria)
        return dao_write.delete_all(self, criteria)

    def claim(
        self,
        criteria: Q,
        claim_fields: Mapping[str, Any],
        limit: int,
        order_by: str | Sequence[str] | None = None,
        hold_back: HoldBack | None = None,
    ) -> list[Entity]:
        """Claim up to ``limit`` rows that match ``criteria`` and return them.

        Each claimed row gets ``claim_fields`` written to it, and the returned
        entities show that post-claim state. The claim is committed before the
        method returns, so call it **outside** an active Unit of Work. Inside
        one, the write waits for the Unit of Work to commit, and other workers
        do not see the claim until then.

        Inside a Unit of Work, a claim returns the instance the Unit of Work
        holds for an aggregate, and the Unit of Work tracks an aggregate the
        claim loads first. A held aggregate's row is not claimed when its stored
        ``_version`` differs from the held one. Two kinds of claim differ: a
        claim on a DAO from :meth:`outside_uow`, and a native claim with no
        savepoint. A claim on a DAO from :meth:`outside_uow` returns new
        instances and skips the version check.

        A provider that declares ``NATIVE_CLAIM`` with ``TRANSACTIONS`` or
        ``SIMULATED_TRANSACTIONS`` must supply ``claim_savepoint()`` on its DAO
        class. On a provider with neither transaction flag, a native claim with
        no savepoint returns the adapter's entities as they are. Inside a Unit
        of Work, that claim can take a held aggregate's row at any version, and
        the Unit of Work does not track the returned entities.

        The PostgreSQL claim binds parameters for each aggregate of the class
        that the Unit of Work holds, and PostgreSQL refuses a statement with
        more than 65,535 parameters.

        Every implementation keeps these promises:

        - No two callers claim the same row. A caller that loses a race for a
          row does not get it.
        - With ``hold_back``, a grouped row is claimed only when every earlier
          row of its group that matches ``hold_back.holds`` is claimed by the
          same call. A row locked by another caller holds the rows behind it.
        - On an aggregate, each claimed row's ``_version`` advances by one,
          and the returned entity carries the new version, so it can be saved
          as it is. A later claim of the row advances the version again, and
          the repository's version check then refuses a save of the entity
          the earlier claim returned.

        ``claim_fields`` must make a claimed row stop matching ``criteria``,
        and must leave out the identifier.
        The call may wait briefly on a row another caller has locked. How a
        lost race shows up depends on the backend; see ADR-0013.

        Args:
            criteria: Selects the rows that can be claimed.
            claim_fields: Values to write on each claimed row.
            limit: The most rows to claim. ``0`` or less claims none.
            order_by: A key, or a list of keys applied in turn, such as
                ``["-priority", "created_at"]``. A ``-`` prefix sorts that key
                descending.
            hold_back: Keeps a grouped row back until the earlier rows of its
                group are claimed with it. ``None`` claims the top rows with no
                grouping.

        Returns:
            The claimed entities, with ``claim_fields`` applied.

        Raises:
            KeyError: A name in ``criteria``, ``claim_fields``, ``order_by`` or
                ``hold_back`` is no domain name of a stored attribute.
            ValidationError: A row's entity refuses ``claim_fields``, such as
                a value object that misses a required attribute. That row is
                unchanged. With the native claim no row is claimed. The
                portable claim keeps the rows it claimed before. Inside a Unit
                of Work, a native claim with a savepoint also undoes each save
                that an invariant made on the same database during the claim. A
                saved aggregate that the Unit of Work held before the claim goes
                back to its state from before the claim.
        """
        names = self.query_names
        order = _order_keys(order_by)
        # Every name is checked before the claim reads a row, so a bad name
        # raises when no row matches too.
        stored_criteria = self._stored_criteria(criteria)
        stored_order = tuple(names.stored_sort_keys(order))
        for name in claim_fields:
            names.resolve(name)
        stored_hold_back = names.stored_hold_back(hold_back) if hold_back else None
        if limit <= 0:
            return []

        if _uses_adapter_operation(self, DatabaseCapabilities.NATIVE_CLAIM):
            adapter = cast(NativeClaimPort, self._adapter)
            # The statement and each held instance read the values, and an
            # iterator gives its items once.
            fields = {name: _materialized(v) for name, v in claim_fields.items()}
            values = names.stored_values(self.query._stored_form_values(fields))
            # ``_write_scope`` records the claim as a write of the Unit of Work.
            written = (
                frozenset()
                if self.is_standalone
                else current_uow._written_classes(self.provider.name)
            )
            with self._write_scope() as session:

                def run_claim(rows: Q) -> list[Any]:
                    return adapter.claim(
                        session, rows, values, limit, stored_order, stored_hold_back
                    )

                savepoint = (
                    None if self.is_standalone else adapter.claim_savepoint(session)
                )
                if savepoint is None:
                    return run_claim(stored_criteria)
                with current_uow._undo_write_records_on_failure(
                    self.provider.name, written
                ):
                    return _claim_in_savepoint(
                        self, savepoint, run_claim, stored_criteria, fields
                    )
        # The portable claim queries through this DAO, which translates again, so
        # it takes the domain names. It converts ``claim_fields`` when it
        # writes them.
        return portable_claim(self, criteria, claim_fields, limit, order, hold_back)

    def delete_top(
        self,
        criteria: Q,
        limit: int,
        order_by: str | None = None,
    ) -> int:
        """Delete up to ``limit`` rows that match ``criteria``.

        Large cleanups use this to delete in fixed-size batches.

        .. warning::

            Like :meth:`delete_all`, this is an **internal framework method**
            reserved for infrastructure needs (outbox cleanup, table pruning).
            It bypasses domain validation, invariants, and the Unit of Work's
            tracking. Do not call it from domain-level code.

        Args:
            criteria: Selects the rows that can be deleted.
            limit: The most rows to delete. ``0`` or less deletes none.
            order_by: One sort key, such as ``"-priority"``, that decides which
                rows go first.

        Returns:
            The number of rows deleted, at most ``limit``.

        Raises:
            KeyError: A name in ``criteria`` or ``order_by`` is no domain name
                of a stored attribute.
        """
        # As in ``claim()``, a bad name raises when no row can be deleted too.
        stored_criteria = self._stored_criteria(criteria)
        stored_order = None
        if order_by:
            [stored_order] = self.query_names.stored_sort_keys([order_by])
        if limit <= 0:
            return 0

        if _uses_adapter_operation(self, DatabaseCapabilities.BOUNDED_DELETE):
            adapter = cast(BoundedDeletePort, self._adapter)
            with self._write_scope() as session:
                return adapter.delete_top(session, stored_criteria, limit, stored_order)
        return portable_delete_top(self, criteria, limit, order_by)

    def get(self, identifier: Any) -> Entity:
        """Return the one entity whose identity is ``identifier``.

        Raises:
            ObjectNotFoundError: No entity has the identifier.
            TooManyObjectsError: More than one entity has the identifier.
        """
        return dao_read.get(self, identifier)

    def find_by(self, **kwargs: Any) -> Entity:
        """Return the one entity whose attributes equal ``kwargs``.

        Raises:
            ObjectNotFoundError: No entity matches.
            TooManyObjectsError: More than one entity matches.
        """
        return dao_read.find_by(self, **kwargs)

    def exists(self, excludes_: dict[str, Any], **filters: Any) -> bool:
        """Return whether any entity matches ``filters`` and none of ``excludes_``."""
        return dao_read.exists(self, excludes_, **filters)

    def create(self, *args: Any, **kwargs: Any) -> Entity:
        """Build an entity from ``kwargs`` and write it as a new row.

        Inside a Unit of Work, the DAO tracks an aggregate in it as saved,
        unless this DAO came from ``outside_uow()``.

        Raises:
            TypeError: A positional argument is passed.
            ValidationError: A field value fails validation, or a unique
                field's value is taken.
        """
        return dao_write.create(self, *args, **kwargs)

    def apply_pre_persist_hooks(self, entity_obj: Any) -> None:
        """Stamp lifecycle timestamp fields, then run aggregate enrichers.

        The stamp sets the ``timestamp(on="save")`` fields.

        Enrichers run only on aggregates the user registered. They never run on
        the framework's internal aggregates, such as outbox rows.

        The ``@invariant.pre`` checks do not run on these writes. On an
        aggregate, the post-invariants run once after the stamping and once
        after each enricher. When a check fails, or a hook raises, that
        hook's writes are undone and the save aborts. A failed check
        raises a ``ValidationError`` whose ``location`` names the hook. A
        ``ValidationError`` the hook raises gets that ``location`` only when
        it has none. Any other exception propagates as it was raised.

        ``save`` calls this unless ``apply_hooks=False``. A caller that must run
        the hooks earlier than the write (so a raising enricher fails before any
        other store is touched) calls it directly and then saves with
        ``apply_hooks=False``.
        """
        dao_write.apply_pre_persist_hooks(self, entity_obj)

    def save(self, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
        """Write a fully formed entity: insert it when never saved, else update it.

        Args:
            entity_obj: The entity to persist.
            apply_hooks: ``False`` skips the pre-persist hooks, which set
                the ``timestamp(on="save")`` fields and run aggregate enrichers. A bulk migration passes
                ``False`` to keep audit fields unchanged. The
                optimistic-concurrency version check still applies.

        Returns:
            The saved entity.

        Raises:
            IncorrectUsageError: The entity's aggregate is inside an open
                ``atomic_change`` block. Also raised inside a ``pre`` or ``post``
                invariant that a field assignment or a change to a child list of the
                aggregate runs, and inside a ``post`` invariant that runs when an
                ``atomic_change`` block ends.
                Nothing is written and no hook runs.
            ValidationError: A field value or a uniqueness constraint fails
                validation.
        """
        return dao_write.save(self, entity_obj, apply_hooks=apply_hooks)

    def save_if_absent(self, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
        """Save ``entity_obj`` unless another row already holds its unique key.

        The unique key is the values of the fields of each ``Index`` declared
        with ``unique=True`` and no ``where`` predicate. This method does not
        check an index with a ``None`` among those values, and leaves such a
        row to the database's own rule for NULLs. When the entity declares no
        such index, this is :meth:`save`.

        When the provider declares ``INSERT_IF_ABSENT``, the adapter checks the
        key and writes the row in one step. A writer that loses a race then also
        gets ``None``. The write runs inside the adapter's ``claim_lock()``. A
        key field declared ``unique=True`` fails its own check before the
        write. The method then returns ``None`` on that ``ValidationError`` when
        another row holds the key. The pre-persist hooks run before the adapter
        checks the key. On ``None``, the entity keeps its
        ``timestamp(on="save")`` values and its enrichers' changes. The method restores only the aggregate's
        version.

        Inside a Unit of Work the memory adapter only stages the row. Another
        session can commit a row with the same key first, after this method has
        returned the entity. When the entity is an aggregate that holds events,
        the session's next flush then raises ``ExpectedVersionError``. That
        flush is the commit's own, or an earlier one, such as the one a
        repository runs to save an aggregate's child entities. The Unit of Work
        rolls back and appends none of its events. A ``@handle`` method re-runs
        on that error under the ``server.version_retry`` setting, and this
        method then returns ``None``. Otherwise the commit drops this row and
        records it in the session's ``dropped_rows``. The commit drops the row
        and keeps the events when a write on the same thread commits the key
        after the Unit of Work's flush.

        Otherwise this method checks for the key, then saves. Two writers that
        check at the same moment can both pass the check. A store with a unique
        index on the key then rejects the second write with its own error. A
        store with no such index, such as Elasticsearch, keeps both rows.

        Args:
            entity_obj: The entity to persist.
            apply_hooks: Passed to :meth:`save`.

        Returns:
            The saved entity, or ``None`` when another row holds the unique key.
            Nothing is written in that case.

        Raises:
            IncorrectUsageError: The entity's aggregate is inside an open
                ``atomic_change`` block. Also raised inside a ``pre`` or ``post``
                invariant that a field assignment or a change to a child list of the
                aggregate runs, and inside a ``post`` invariant that runs when an
                ``atomic_change`` block ends.
                Nothing is written, even when another row holds the unique key.
            ValidationError: ``save`` rejected the entity, and no other row
                holds the unique key.
            ExpectedVersionError: The stored version of a saved aggregate
                differs from the version it was loaded at. On a SQL provider,
                also when an earlier write in the session is stale, because
                this method flushes the session first.
        """
        return dao_write.save_if_absent(self, entity_obj, apply_hooks=apply_hooks)

    def _save_all_if_absent(self, aggregates: Sequence[Any]) -> None:
        """Save each aggregate unless another row holds its unique key.

        The aggregates' pre-persist hooks have already run. The adapter writes
        new aggregates in one savepoint when it can. Otherwise, or when the
        database rejects a row, or a row fails a unique-field check, each
        aggregate goes through :meth:`save_if_absent`, which saves a stored
        aggregate again. A row-by-row save raises what :meth:`save_if_absent`
        raises.

        Raises:
            IncorrectUsageError: An aggregate is inside an open ``atomic_change`` block.
                Also raised inside a ``pre`` or ``post`` invariant that a field
                assignment or a change to a child list of the aggregate runs, and
                inside a ``post`` invariant that runs when an ``atomic_change``
                block ends.
        """
        dao_write._save_all_if_absent(self, aggregates)

    def _save_if_key_free(self, entity_obj: Any, *, apply_hooks: bool) -> Any:
        """Check for ``entity_obj``'s unique key, then save it when no row holds it.

        Returns ``None`` when another row holds the key.
        """
        return dao_write._save_if_key_free(self, entity_obj, apply_hooks=apply_hooks)

    @deprecated_from_registry("dao_update")
    def update(
        self,
        entity_obj: Any,
        *data: Any,
        apply_hooks: bool = True,
        **kwargs: Any,
    ) -> Entity:
        """Apply a field patch to an existing entity and persist it.

        .. deprecated:: 0.18.0
            The patch-and-persist path is deprecated and is removed in v0.20.0.
            Load the aggregate, invoke a behaviour method that applies the
            change, and persist it with ``repository.add()`` instead.

        Applies the values, checks uniqueness, then persists the entity the
        way :meth:`save` does. An aggregate update advances its version, sets
        the ``timestamp(on="save")`` fields, and runs pre-persist enrichers.

        Takes the values as a dictionary or as keyword arguments::

            >>> dao.update(user, {'age': 10})
            >>> dao.update(user, age=10)

        ``apply_hooks`` is a reserved keyword argument. To patch a field named
        ``apply_hooks``, use the dictionary form
        (``dao.update(user, {'apply_hooks': ...})``).

        Args:
            entity_obj: The persisted entity to update.
            *data: A dictionary of values to apply.
            apply_hooks: When ``False``, skip the pre-persist hooks
                (timestamp stamping and enrichers). The optimistic-concurrency
                version check still applies. See :meth:`save`.
            **kwargs: Values to apply, as keyword arguments.

        Returns:
            The updated entity.

        Raises:
            IncorrectUsageError: The entity's aggregate is inside an open
                ``atomic_change`` block. Also raised inside a ``pre`` or ``post``
                invariant that a field assignment or a change to a child list of the
                aggregate runs, and inside a ``post`` invariant that runs when an
                ``atomic_change`` block ends.
                Nothing is applied or written.
            ObjectNotFoundError: ``entity_obj`` was never persisted.
            TransactionError: The Unit of Work started in another domain than
                this DAO's. Nothing is applied or written.
            ValidationError: A field value or a uniqueness constraint fails
                validation.
            ExpectedVersionError: The stored aggregate has a newer version.
        """
        return self._apply_update(entity_obj, *data, apply_hooks=apply_hooks, **kwargs)

    def _apply_update(
        self,
        entity_obj: Any,
        *data: Any,
        apply_hooks: bool = True,
        **kwargs: Any,
    ) -> Entity:
        """Apply a field patch to an existing entity and persist it, with no warning.

        :meth:`update` raises the deprecation warning and calls this method.
        ``QuerySet.update`` warns once and calls this method for each matched
        row.
        """
        return dao_write._apply_update(
            self, entity_obj, *data, apply_hooks=apply_hooks, **kwargs
        )

    def delete(self, entity_obj: Any) -> Any:
        """Delete ``entity_obj``'s row unless it is destroyed, then mark it destroyed.

        Returns:
            The entity.

        Raises:
            Exception: The adapter's error, logged and re-raised.
        """
        return dao_write.delete(self, entity_obj)

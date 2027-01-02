"""The repository base class and the factory that registers a repository."""

import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import lru_cache
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

from protean.core.aggregate import Aggregate, _reject_save_inside_atomic_change
from protean.core.entity import check_after
from protean.core.unit_of_work import UnitOfWork, _reject_add_of
from protean.domain.context import has_domain_context
from protean.exceptions import (
    IncorrectUsageError,
    NotSupportedError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields.association import _HasMany, _HasOne, _pending_removals
from protean.fields.tempdata import (
    HasManyChanges,
    HasOneChanges,
    child_key,
    given_children,
    has_row,
    only_loaded,
    put_back_loaded,
    stored_children,
    take_loaded,
)
from protean.infra.dao import DAO
from protean.infra.dao_write import update_timestamp_fields
from protean.ir.diagnostics import DiagnosticCode
from protean.port.database import DatabaseModelPort
from protean.utils import (
    DomainObjects,
    _derive_element_class,
    _fully_qualified_name,
)
from protean.utils.container import Element, OptionsMixin
from protean.utils.globals import current_uow, g
from protean.utils.query import Q
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    association_fields,
    has_association_fields,
)
from protean.utils.telemetry import set_span_error

if TYPE_CHECKING:
    from protean.core.queryset import QuerySet, ResultSet
    from protean.domain import Domain
    from protean.infra.database import Database

logger = logging.getLogger(__name__)


class Repository(Element, OptionsMixin):
    """Base class for repositories, which load and persist aggregates.

    A repository persists and loads a whole aggregate, with its child
    entities, inside the active Unit of Work. A custom repository adds query
    methods named in the language of the domain. A method that overrides
    ``add()`` or ``get()`` should call the parent method first.
    Repositories have no delete or remove method.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other repositories. A class statement does not register it in a domain. |
    | ``database_type`` | ``str`` | ``"ALL"`` | The database type this repository serves, as ``"ALL"`` or the ``database_type`` of a registered database adapter, such as ``"postgresql"``. It is not a provider name. ``"ALL"`` serves every database type that has no repository of its own. |
    | ``part_of`` | ``type`` or ``str`` | Required | The aggregate this repository persists, as the class or its name. It must be an aggregate that is not event sourced. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this repository. |

    Args:
        domain: The domain the repository belongs to.
        provider: The database provider that stores the aggregate.
    """

    element_type = DomainObjects.REPOSITORY

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            deprecated: str | dict[str, str] | None = None,
            database_type: str = "ALL",
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
        ) -> None: ...

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("database_type", "ALL"),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    _renamed_options: ClassVar[Mapping[str, str]] = {"database": "database_type"}

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is Repository:
            raise NotSupportedError("Repository cannot be instantiated")
        return super().__new__(cls)

    def __init__(self, domain: "Domain", provider: "Database") -> None:
        self._domain = domain
        self._provider = provider

    @property
    @lru_cache
    def _database_model(self) -> type[DatabaseModelPort]:
        """Return the database model class for ``part_of`` on this provider."""
        # A model registered for the provider's database type takes precedence
        # over a generic model. A generic model is registered under
        # ``database_type=None``.
        entity_models = self._domain._database_models.get(
            _fully_qualified_name(self.meta_.part_of), {}
        )
        database_type = self._provider._database_type
        custom_model_cls = entity_models.get(database_type) or entity_models.get(None)

        # The provider decorates a custom model, or builds one when there is none.
        return self._provider._model_for(self.meta_.part_of, custom_model_cls)

    @property
    @lru_cache
    def _dao(self) -> DAO:
        """Return the Data Access Object for this repository's aggregate.

        Application code uses ``query``, ``find_by()``, ``find()`` and
        ``exists()``. Infrastructure work such as hard deletion and test
        teardown uses the DAO directly.
        """
        # The domain-level model keeps an explicitly registered database model
        # in use.
        adapter = self._provider._dao_for(self.meta_.part_of, self._database_model)
        return DAO(self._domain, self._provider, adapter)

    def _delete_in_batches(self, criteria: Q, batch_size: int) -> int:
        """Delete rows matching ``criteria`` in batches and return the total deleted.

        Outside a Unit of Work, each batch commits before the next begins. A
        large backlog then clears without one long-held lock or one large
        transaction. The outbox and the consume-side idempotency
        cleanup use it.
        """
        # ``delete_top`` returns 0 for a limit below 1, and ``0 < batch_size``
        # is then False, so the loop would never end. The user sets
        # ``batch_size`` through the ``--batch-size`` option.
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        total = 0
        while True:
            deleted = self._dao.delete_top(criteria, limit=batch_size)
            total += deleted
            if deleted < batch_size:
                break
        return total

    @property
    def query(self) -> "QuerySet":
        """Return a ``QuerySet`` that filters the aggregate's data store.

        Custom repository methods use it in place of ``self._dao.query``::

            class PersonRepository(Repository, part_of=Person):
                def adults(self):
                    return self.query.filter(age__gte=18).all().items
        """
        return self._dao.query

    def find_by(self, **kwargs: Any) -> Any:
        """Return the one aggregate that matches the keyword criteria.

        Raises:
            ObjectNotFoundError: When no aggregate matches.
            TooManyObjectsError: When more than one aggregate matches.

        Example::

            class PersonRepository(Repository, part_of=Person):
                def find_by_email(self, email: str) -> Person:
                    return self.find_by(email=email)
        """
        item = self._dao.find_by(**kwargs)
        self._prewarm_associations(item)
        return item

    def find(self, criteria: Q) -> "ResultSet":
        """Return a ``ResultSet`` of the aggregates that match ``criteria``.

        ``Q`` objects compose, so a domain-named function can return a
        reusable criteria expression::

            from protean.utils.query import Q

            def overdue_orders() -> Q:
                return Q(status="pending", due_date__lt=datetime.now(UTC))

            results = repo.find(overdue_orders())
            results = repo.find(overdue_orders() & Q(total__gte=5000))
        """
        return self.query.filter(criteria).all()

    def exists(self, criteria: Q) -> bool:
        """Return whether any aggregate matches ``criteria``.

        It runs the same query as ``find()`` and counts the returned rows.
        Every matching aggregate is read from the database::

            if repo.exists(Q(email="john@example.com")):
                raise ValueError("Email already taken")
        """
        return self.query.filter(criteria).all().total > 0

    def add(self, item: Any) -> Any:
        """Persist a new or changed aggregate or projection, with its child entities.

        Inside an active Unit of Work, the changes are written in its
        transaction and committed when it commits. Otherwise they are committed
        before ``add()`` returns.

        Returns:
            The item passed in.

        Raises:
            IncorrectUsageError: The aggregate is inside an open ``atomic_change``
                block. Also raised inside a ``pre`` or ``post`` invariant that a
                field assignment or a change to a child list of the aggregate runs,
                and inside a ``post`` invariant that runs when an ``atomic_change``
                block ends. Also raised for a shallow copy of such an aggregate when
                the save would write or delete a child that the two share. No row is
                written.
            ValidationError: A new object in a single child field has the identity of
                the stored child, or one in a child list has the identity of a child
                removed from that list of the same entity, and an invariant fails
                without the stored entities that the save deletes. The same check
                covers each new entity under such an object. No row is written.
            TransactionError: The active Unit of Work started in another
                domain, or no Unit of Work is active and another domain's
                context is. No row is written.
        """
        if has_domain_context():
            g._access_log_repo_saves = getattr(g, "_access_log_repo_saves", 0) + 1

        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.add",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.aggregate.type", item.__class__.__name__)
            span.set_attribute("protean.provider", self._provider.name)

            try:
                return self._do_add(item)
            except Exception as exc:
                set_span_error(span, exc)
                raise

    def _do_add(self, item: Any) -> Any:
        # Reject before a Unit of Work starts, so nothing needs a rollback.
        _reject_add_of(self._domain)
        _reject_save_inside_atomic_change(item)
        if has_association_fields(item):
            _reject_children_inside_open_change(item)

        # Command and event handlers run inside a Unit of Work, so one in
        # progress is the active session. A call outside one gets its own Unit
        # of Work, committed below.
        own_current_uow = None
        if not (current_uow and current_uow.in_progress):
            own_current_uow = UnitOfWork()
            own_current_uow.start()

        try:
            # Both calls can raise, so they run before any row is written. The
            # first one records no change, so its error leaves nothing to put back.
            if has_association_fields(item):
                _refuse_partial_replacement(self, item)
                _drop_loaded_children(self, item)

            # The root save clears the flags that ``changed`` is computed from.
            changed = _is_new_or_changed(self, item)
            # The root is saved before its child entities, because MSSQL, MySQL
            # with InnoDB and SQLite with ``PRAGMA foreign_keys`` check a
            # child's foreign key on insert.
            root_saved = _save_root(self, item, changed=changed)

            if changed and _has_fact_events(item):
                _save_children_and_raise_fact_event(self, item)
            else:
                _save_children(self, item, root_saved=root_saved)

            if own_current_uow:
                own_current_uow.commit()
        except Exception:
            # A save or flush can raise, such as ``ExpectedVersionError`` on a
            # concurrent conflict, which a change to a child alone can cause.
            # The rollback keeps a standalone ``add`` from leaving its Unit of
            # Work in progress for the next operation. On SQLAlchemy, it also
            # keeps the session from needing a rollback. A caller's Unit of Work is left
            # for the caller's ``with`` block to unwind.
            if own_current_uow and own_current_uow.in_progress:
                own_current_uow.rollback()
            raise

        return item

    def _persist_child(self, child_cls: type[Any], item: Any) -> None:
        dao = self._domain.repository_for(child_cls)._dao
        if item.state_.changed_links:
            _write_links(dao, item)
        else:
            dao.save(item)

    def _remove_child(self, child_cls: type[Any], item: Any) -> None:
        self._domain.repository_for(child_cls)._dao.delete(item)

    def _has_changed_child(self, entity: Any) -> bool:
        """Return whether the save has a child below ``entity`` to write or delete.

        That is a child that was edited, added or removed, or a held child that
        has no row: a new one, or one whose row an earlier save deleted. The
        assignment of a ``_HasOne`` child on ``entity`` itself is not checked,
        because it marks ``entity`` changed. The flags of the child it holds are
        checked.
        """
        # The root carries the version for optimistic concurrency, so a change
        # confined to its children re-saves the root. Two adds loaded from one
        # version could otherwise both be stored and together break an
        # invariant that each one passed.
        #
        # A new ``_HasOne`` child marks its parent changed, and the save of the parent
        # clears that flag. When the insert of the child then fails on a provider that
        # keeps the parent's row, only the child's own flag shows the pending insert.
        return _has_pending_add_or_remove(entity) or any(
            child.state_.is_new
            or child.state_.is_changed
            or child.state_.is_destroyed
            or self._has_changed_child(child)
            for child in _direct_children(entity)
        )

    def _sync_children(self, entity: Any, rows: "_SavedRows | None" = None) -> None:
        """Write the changes to child entities at every depth.

        ``rows`` collects the key of each row this save deletes, so a row
        reached twice is deleted once. A child that moved from one field of
        ``entity`` to another keeps its row. So does a child that moved to
        another entity of the aggregate and back. A child object that two fields of
        ``entity`` hold is written once.

        The association temp caches of ``entity`` are cleared after its DAO
        operations succeed. A child added to a ``_HasMany`` field leaves its cache
        earlier, once its row is written. On a failure, ``add`` rolls back a Unit of
        Work it started itself. A caller's Unit of Work rolls back when the
        caller's ``with`` block exits on the exception. On a provider that undoes
        the writes, the rollback puts back the changed caches and the entities'
        new, changed and destroyed flags. A retry of ``repo.add()`` then writes
        every change again.
        """
        if rows is None:
            rows = _SavedRows(kept=_kept_rows(entity))
        # The writes below take children out of the trackers. A rollback that undoes
        # those writes merges these copies back into the trackers.
        for field_name, changes in entity._temp_cache.items():
            if isinstance(changes, HasManyChanges):
                current_uow._state_undo.record_tracker(
                    self._provider.name, entity, field_name, changes
                )
        cache_clears: list[tuple[Any, str]] = []
        held = _HeldRows(moved=_moved_children(entity), stored=_stored_in_place(entity))
        # A child that one field removed and another field holds keeps its
        # row, and the field that holds it now updates the row.
        rows.kept |= held.moved
        # One of these children can be removed by a later field than the one that holds
        # the new object, and the insert fails while the old row exists.
        _delete_replaced_in_another_has_one(self, entity, rows, held)

        for field_name, field in association_fields(entity).items():
            if isinstance(field, _HasMany):
                _sync_has_many(self, entity, field_name, field, rows, held)
                cache_clears.append((entity, field_name))
                _sync_grandchildren(self, entity, field_name, field, rows)
            else:
                # ``_HasOne`` and ``_HasMany`` are the only association fields.
                assert isinstance(field, _HasOne)
                if _sync_has_one(self, entity, field_name, field, rows, held):
                    cache_clears.append((entity, field_name))
                _sync_grandchildren(self, entity, field_name, field, rows)
            # A ``_HasOne`` tracker keeps its change until ``_clear_caches`` runs, so the
            # trackers do not tell the next field which children this one wrote.
            held.synced.update(
                (cast("Any", field).to_cls, id(child))
                for child in _loaded_children(entity, field_name)
            )

        _clear_caches(self._provider.name, cache_clears)

    def _prewarm_associations(self, aggregate: Any) -> None:
        """Load every association field of ``aggregate`` into the field cache.

        Loading an aggregate returns the whole aggregate boundary. Reading each
        ``_HasMany`` and ``_HasOne`` descriptor fetches the child entities once
        and caches them, so a later read makes no database round-trip.
        """
        if not has_association_fields(aggregate):
            return
        for field_name in association_fields(aggregate):
            getattr(aggregate, field_name)

    def get(self, identifier: Any) -> Any:
        """Load the aggregate with ``identifier``, together with its child entities.

        ``identifier`` may be the text form of a ``UUID`` identity, or of an
        added ``id`` on an ``integer`` domain.

        Raises:
            ObjectNotFoundError: When no aggregate has ``identifier``.
            ValidationError: When the identifier field holds a ``UUID`` and
                ``identifier`` is not a UUID, or when it is the added ``id`` on
                an ``integer`` domain and ``identifier`` is neither an ``int``
                nor digit text. ``None`` does not raise it.
        """
        if has_domain_context():
            g._access_log_repo_loads = getattr(g, "_access_log_repo_loads", 0) + 1

        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.get",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
            span.set_attribute("protean.provider", self._provider.name)

            try:
                item = self._dao.get(identifier)
                self._prewarm_associations(item)
                return item
            except Exception as exc:
                set_span_error(span, exc)
                raise

    def get_or_none(self, identifier: Any) -> Any | None:
        """Load an aggregate as ``get()`` does, and return None when none matches.

        It never raises ``ObjectNotFoundError``. Every other error, such as
        ``TooManyObjectsError``, the ``ValidationError`` that ``get()`` raises
        for an ``identifier`` the field cannot hold, or a provider or connection
        error, propagates.
        Use ``get()`` when a missing identifier is a failure.
        """
        if has_domain_context():
            g._access_log_repo_loads = getattr(g, "_access_log_repo_loads", 0) + 1

        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.get_or_none",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
            span.set_attribute("protean.provider", self._provider.name)

            try:
                item = self._dao.get(identifier)
                self._prewarm_associations(item)
                return item
            except ObjectNotFoundError:
                return None
            except Exception as exc:
                set_span_error(span, exc)
                raise


@dataclass(slots=True)
class _SavedRows:
    """The ``(class, identity)`` of each child row that one save keeps or has deleted."""

    kept: set[tuple[type[Any], Any]]
    deleted: set[tuple[type[Any], Any]] = dataclass_field(default_factory=set)


@dataclass(slots=True)
class _HeldRows:
    """The children of one parent that have a row, while its fields are saved in turn.

    ``moved`` and ``stored`` hold ``(class, identity)`` keys. ``synced`` holds the
    ``(class, id())`` of each child object that the fields saved so far hold.
    """

    moved: set[tuple[type[Any], Any]]
    stored: set[tuple[type[Any], Any]]
    synced: set[tuple[Any, int]] = dataclass_field(default_factory=set)

    def is_written(self, child_cls: type[Any], item: Any) -> bool:
        """Return whether a field saved earlier holds ``item``, and its row is up to date."""
        # Another object with the same identity can hold other values, so ``synced``
        # names the object.
        return (
            (child_cls, id(item)) in self.synced
            and has_row(item)
            and not item.state_.is_changed
        )


def _is_new_or_changed(repo: Repository, item: Any) -> bool:
    """Return whether ``item`` is new, changed itself or in a child, or due a fact event."""
    return (
        not item.state_.is_persisted
        or item.state_.is_changed
        or item.state_.fact_event_due
        or repo._has_changed_child(item)
    )


def _save_root(repo: Repository, item: Any, *, changed: bool) -> bool:
    """Save ``item`` itself when it needs a write, and return whether it was saved.

    An item that is new or ``changed`` is saved, and so is an aggregate with
    only pending events.
    """
    # Events raised by child entities leave the aggregate's own fields
    # unchanged. The save increments ``_version`` and tracks the aggregate
    # in the identity map. ``_gather_events`` collects its events from
    # there on commit.
    if changed or (item.element_type == DomainObjects.AGGREGATE and item._events):
        repo._dao.save(item)
        return True

    return False


def _save_children(repo: Repository, item: Any, *, root_saved: bool) -> None:
    """Write the changes to the child entities of ``item``, after its own row."""
    if not has_association_fields(item):
        return

    # Under an active Unit of Work the root save is only buffered. The flush
    # writes the root row before the child inserts. The generated models carry
    # no foreign-key metadata, so the ORM cannot order the inserts itself at
    # commit.
    if root_saved:
        repo._dao.flush()
    repo._sync_children(item)


def _save_children_and_raise_fact_event(repo: Repository, item: Any) -> None:
    """Write the child entities of a saved ``item``, then raise its fact event.

    When either step raises, ``item`` is marked as due a fact event, and the next
    ``add`` that succeeds raises it. A rollback that undoes the save puts the mark
    back to its value from before the transaction's first save.
    """
    try:
        # The save of a child sets its timestamps, and the fact event holds them.
        _save_children(repo, item, root_saved=True)
        _raise_fact_event(repo, item)
    except BaseException:
        # The root save cleared the changed flag. A provider without transactions
        # keeps that save, so no rollback puts the flag back.
        item.state_.fact_event_due = True
        raise


def _has_fact_events(item: Any) -> bool:
    return bool(item.element_type == DomainObjects.AGGREGATE and item.meta_.fact_events)


def _raise_fact_event(repo: Repository, item: Any) -> None:
    """Raise the fact event of ``item``, and record it for a rollback.

    A rollback removes the event only on a provider that undoes the writes.
    """
    payload = item.to_dict()

    payload.pop("state_", None)
    payload.pop("_version", None)

    fact_event = item._fact_event_cls.from_dict(payload, rebuild=True)
    item.raise_(fact_event)
    # ``raise_`` stores an enriched copy of the event.
    current_uow._state_undo.record_fact_event(
        repo._provider.name, item, item._events[-1]
    )
    item.state_.fact_event_due = False


def _has_pending_add_or_remove(entity: Any) -> bool:
    """Return whether a ``_HasMany`` field of ``entity`` has a child to insert or delete."""
    # The flags of the held children do not show every such change. A removed child
    # has left the collection, and an added one can be stored already. A repository
    # also saves projections, which have no association fields and no
    # ``_temp_cache``.
    return any(
        isinstance(changes := entity._temp_cache.get(field_name), HasManyChanges)
        and (changes.added or changes.removed)
        for field_name in association_fields(entity)
    )


def _direct_children(entity: Any) -> Iterator[Any]:
    """Yield the child entities of ``entity`` one level down, field by field.

    An unset ``_HasOne`` yields nothing.
    """
    for field_name, field in association_fields(entity).items():
        if isinstance(field, _HasMany):
            yield from getattr(entity, field_name)
        else:
            # ``_HasOne`` and ``_HasMany`` are the only association fields.
            child = getattr(entity, field_name)
            if child is not None:
                yield child


def _sync_has_many(
    repo: Repository,
    entity: Any,
    field_name: str,
    field: _HasMany,
    rows: _SavedRows,
    held: _HeldRows,
) -> None:
    """Write the removals, updates and additions of one ``_HasMany``, in that order.

    An added child that already has a row under ``entity`` is updated, unless an
    earlier field wrote it. A held child whose row an earlier save deleted is
    inserted.
    """
    # Associations resolve ``to_cls`` to a class when the domain initializes.
    child_cls = cast("type[Any]", field.to_cls)
    cache = entity._temp_cache.get(field_name)
    if cache is None:
        cache = HasManyChanges()

    # An edited child can take a unique value that a removed child still holds in
    # storage, so the removals come first.
    for item in cache.removed.values():
        if not _stored_outside_field(entity, field, item):
            _remove_with_descendants(repo, child_cls, item, rows)

    for index, item in enumerate(
        _changed_and_not_added(getattr(entity, field_name), cache)
    ):
        if index or cache.removed:
            # The write runs no query when the session already holds the row, so it
            # can wait for one flush together with the writes before it. The ORM
            # then sends the updates by primary key, and the deletes last.
            repo._dao.flush()
        repo._persist_child(child_cls, item)

    # The loop takes each child out of ``cache.added``, so it reads a copy.
    for key, item in list(cache.added.items()):
        _write_added(repo, child_cls, item, rows, held)
        # A later write can fail on a provider that keeps this row. The next ``add``
        # would then insert the row again, and would not delete it when the caller
        # had removed ``item``.
        del cache.added[key]
        cache.removed.pop(child_key(item), None)

    for item in getattr(entity, field_name):
        if item.state_.is_destroyed:
            _mark_for_insert(repo, item)
            repo._persist_child(child_cls, item)


def _write_links(dao: DAO, item: Any) -> None:
    """Write the changed links of ``item`` and the timestamps that a save sets to its row.

    Every other column stays as stored.

    Raises:
        ObjectNotFoundError: ``item`` has no row.
        ValidationError: The aggregate fails an invariant with the new timestamps.
    """
    state = item.state_
    current_uow._state_undo.record_flags(dao.provider.name, item)
    row = dao.get(_identity_of(item))
    links = state.changed_links
    # ``row`` has no aggregate, so the hooks run on ``item`` to check the invariants.
    dao.apply_pre_persist_hooks(item)
    # A timestamp write clears the links. A retry after a failed write needs them.
    state.changed_links = links
    for name in (*links, *update_timestamp_fields(item)):
        row.__dict__[name] = getattr(item, name)
    row.state_._mark_changed()
    dao.save(row, apply_hooks=False)
    state._mark_saved()
    state.number_save()


def _write_added(
    repo: Repository,
    child_cls: type[Any],
    item: Any,
    rows: _SavedRows,
    held: _HeldRows,
) -> None:
    """Write the row of an added ``item``.

    An ``item`` that moved from another field of the parent is updated, and so is one
    that another field stores. Any other ``item`` is inserted. An ``item`` that an
    earlier field wrote is not written again.
    """
    if held.is_written(child_cls, item):
        return
    key = (child_cls, _identity_of(item))
    if key in held.moved or key in held.stored:
        if not item.state_.is_changed:
            item.state_._mark_changed()
    else:
        _mark_for_insert(repo, item)
        if key in rows.deleted:
            _mark_deleted_children(repo, item, rows)
    repo._persist_child(child_cls, item)


def _changed_and_not_added(children: list[Any], cache: HasManyChanges) -> Iterator[Any]:
    """Yield each changed child in ``children`` that ``cache`` does not hold as added."""
    # An added child can have no row to update.
    added = {id(item) for item in cache.added.values()}
    for item in children:
        if item.state_.is_changed and id(item) not in added:
            yield item


def _mark_for_insert(repo: Repository, item: Any) -> None:
    """Mark ``item`` new, and mark the stored entities it holds as deleted.

    The save inserts each of those entities when it reaches it. The pending
    removals of ``item`` are dropped, because an entity removed from it can have a
    new row under another parent.

    The caller inserts ``item`` next. The insert fails when the row of ``item``
    still exists, as it does for an entity moved from a parent that this save has
    not reached yet.
    """
    undo = current_uow._state_undo
    if item.state_.is_persisted:
        _drop_removals(repo, item)
        for field_name in association_fields(item):
            for child in stored_children(item, field_name).values():
                undo.record_flags(repo._provider.name, child)
                child.state_._mark_destroyed()
    undo.record_flags(repo._provider.name, item)
    item.state_._mark_new()


def _drop_removals(repo: Repository, item: Any) -> None:
    """Clear the pending removals of ``item``, and keep a copy for a rollback."""
    for field_name, changes in item._temp_cache.items():
        current_uow._state_undo.record_tracker(
            repo._provider.name, item, field_name, changes
        )
        if isinstance(changes, HasManyChanges):
            changes.removed = {}
        elif changes.old_value is not None:
            changes.old_value = None
            changes.change = "ADDED" if getattr(item, field_name) else None


def _kept_rows(entity: Any) -> set[tuple[type[Any], Any]]:
    """Return the ``(class, identity)`` of each stored child that the tree under ``entity`` holds unmoved.

    Another entity of the tree can still record such a child as removed, after
    the child moved there and back. Only loaded children are read, because a
    move loads the field.
    """
    kept: set[tuple[type[Any], Any]] = set()
    moved = _moved_children(entity) if entity._temp_cache else set()
    for field_name, field in association_fields(entity).items():
        stored = stored_children(entity, field_name)
        # ``_HasOne`` and ``_HasMany`` are the only association fields.
        assert isinstance(field, (_HasMany, _HasOne))
        child_cls = cast("type[Any]", field.to_cls)
        for child in _loaded_children(entity, field_name):
            key = (child_cls, _identity_of(child))
            if stored.get(child_key(child)) is child:
                kept.add(key)
            elif key not in moved:
                # The save inserts this child, and deletes the rows under the
                # stored child it replaces.
                continue
            kept |= _kept_rows(child)
    return kept


def _loaded_children(entity: Any, field_name: str) -> list[Any]:
    """Return the children that one field of ``entity`` holds, without loading the field."""
    held = entity.state_.fields_cache.get(field_name)
    children = held if isinstance(held, list) else [held]
    return [child for child in children if child is not None]


def _stored_in_place(entity: Any) -> set[tuple[type[Any], Any]]:
    """Return the ``(class, identity)`` of each held child of ``entity`` whose row does not wait for this save.

    A child assigned to a ``_HasOne`` counts when it has a row. A child added to a
    ``_HasMany`` since the last save does not count.
    """
    keys: set[tuple[type[Any], Any]] = set()
    for field_name, field in association_fields(entity).items():
        # ``_HasOne`` and ``_HasMany`` are the only association fields.
        assert isinstance(field, (_HasMany, _HasOne))
        children = [c for c in _loaded_children(entity, field_name) if has_row(c)]
        if isinstance(field, _HasMany):
            stored = stored_children(entity, field_name)
            children = [c for c in children if stored.get(child_key(c)) is c]
        keys.update(_keys(cast("type[Any]", field.to_cls), children))
    return keys


def _identity_of(entity: Any) -> Any:
    return getattr(entity, getattr(entity, _ID_FIELD_NAME))


def _moved_children(entity: Any) -> set[tuple[type[Any], Any]]:
    """Return the ``(class, identity)`` of each child that one field of ``entity`` removed and another field holds.

    A new object in a ``_HasOne`` field replaces the stored child of its identity that
    another ``_HasOne`` field removed, so that child is left out.
    """
    new: set[tuple[type[Any], Any]] = set()
    replaceable: set[tuple[type[Any], Any]] = set()
    held: dict[tuple[type[Any], Any], str] = {}
    removed: dict[tuple[type[Any], Any], str] = {}
    for field_name, field in association_fields(entity).items():
        # ``_HasOne`` and ``_HasMany`` are the only association fields.
        assert isinstance(field, (_HasMany, _HasOne))
        # Associations resolve ``to_cls`` to a class when the domain initializes.
        child_cls = cast("type[Any]", field.to_cls)
        current, gone = _held_and_removed(entity, field_name, field)
        held.update(dict.fromkeys(_keys(child_cls, current), field_name))
        removed.update(dict.fromkeys(_keys(child_cls, gone), field_name))
        if isinstance(field, _HasOne):
            new.update(_keys(child_cls, [c for c in current if _is_new(c)]))
            replaceable.update(_keys(child_cls, gone))
    moved = {key for key, name in removed.items() if held.get(key, name) != name}
    return moved - (new & replaceable)


def _is_new(child: Any) -> bool:
    return child is not None and child.state_.is_new


def _held_and_removed(
    entity: Any, field_name: str, field: _HasMany | _HasOne
) -> tuple[list[Any], list[Any]]:
    """Return the children ``field`` holds and the children it removed since the last save."""
    cache = entity._temp_cache.get(field_name)
    if isinstance(field, _HasMany):
        gone = list(cache.removed.values()) if cache else []
        return list(getattr(entity, field_name)), gone
    gone = [cache.old_value] if isinstance(cache, HasOneChanges) else []
    return [getattr(entity, field_name)], gone


def _keys(child_cls: type[Any], children: list[Any]) -> list[tuple[type[Any], Any]]:
    return [(child_cls, _identity_of(child)) for child in children if child is not None]


def _sync_has_one(
    repo: Repository,
    entity: Any,
    field_name: str,
    field: _HasOne,
    rows: _SavedRows,
    held: _HeldRows,
) -> bool:
    """Write the change of one ``_HasOne``, and return whether its cache needs clearing.

    The cache needs clearing only when it recorded an assignment.
    """
    # Associations resolve ``to_cls`` to a class when the domain initializes.
    child_cls = cast("type[Any]", field.to_cls)
    cache = entity._temp_cache.get(field_name)
    if cache is None:
        cache = HasOneChanges()

    replaced = cache.old_value
    if replaced is not None and _stored_outside_field(entity, field, replaced):
        replaced = None

    item = getattr(entity, field_name)
    if item is not None and item.state_.is_destroyed:
        # ``item`` can hold a stored entity of the child it replaces. Marking ``item``
        # first would mark that entity deleted while it still has its row.
        if replaced is not None:
            _remove_with_descendants(repo, child_cls, replaced, rows)
        _mark_for_insert(repo, item)
        if not cache.change:
            repo._persist_child(child_cls, item)
            return False

    # An assigned child can carry the changed flag, such as one that moved from another
    # field. ``_sync_has_one_change`` writes it, after it deletes any replaced child.
    if not cache.change:
        if item is not None and item.state_.is_changed and not item.state_.is_new:
            repo._persist_child(child_cls, item)
        return False

    _sync_has_one_change(repo, child_cls, item, cache.change, replaced, rows, held)
    return True


def _delete_replaced_in_another_has_one(
    repo: Repository, entity: Any, rows: _SavedRows, held: _HeldRows
) -> None:
    """Delete each stored child that a ``_HasOne`` of ``entity`` removed and a new object in another one replaces.

    Each stored entity given to a new object in a ``_HasOne`` of ``entity`` is then
    marked deleted when its row was deleted.
    """
    new: list[Any] = []
    replaces = False
    for field_name, field in association_fields(entity).items():
        item = entity.state_.fields_cache.get(field_name)
        if not isinstance(field, _HasOne) or not _is_new(item):
            continue
        new.append(item)
        child_cls = cast("type[Any]", field.to_cls)
        for child in _replaced_in_another_has_one(entity, field_name, item):
            _write_kept_from_inside(repo, entity, child, rows, held)
            _remove_with_descendants(repo, child_cls, child, rows)
            replaces = True

    # A new object can hold a loaded copy of an entity under any of the deleted
    # children, so the marks wait for the last delete.
    if replaces:
        for item in new:
            _mark_deleted_children(repo, item, rows)


def _write_kept_from_inside(
    repo: Repository, entity: Any, replaced: Any, rows: _SavedRows, held: _HeldRows
) -> None:
    """Write and flush each changed child of ``entity`` that comes from inside ``replaced`` and keeps its row."""
    written = False
    for field_name, field in association_fields(entity).items():
        child_cls = cast("type[Any]", cast("_HasMany | _HasOne", field).to_cls)
        for child in _loaded_children(entity, field_name):
            key = (child_cls, _identity_of(child))
            if (
                key in rows.kept
                and has_row(child)
                and child.state_.is_changed
                and _is_enclosed_in(replaced, key)
            ):
                repo._persist_child(child_cls, child)
                held.synced.add((child_cls, id(child)))
                written = True
    if written:
        # The stored link of such a child can refer to a row that the delete of
        # ``replaced`` removes, and a database can enforce the foreign key.
        repo._dao.flush()


def _replaced_in_another_has_one(
    entity: Any, field_name: str, new: Any
) -> Iterator[Any]:
    """Yield each stored child with the identity of ``new`` that a ``_HasOne`` beside ``field_name`` removed."""
    for other_name, other in _has_one_beside(entity, field_name):
        cache = entity._temp_cache.get(other_name)
        child = cache.old_value if cache is not None else None
        if (
            child is not None
            and _identity_of(child) == _identity_of(new)
            and not _stored_outside_field(entity, other, child)
        ):
            yield child


def _has_one_beside(entity: Any, field_name: str) -> Iterator[tuple[str, _HasOne]]:
    """Yield ``(name, field)`` for each other ``_HasOne`` of ``entity`` with the target class of ``field_name``."""
    fields = association_fields(entity)
    target = cast("_HasOne", fields[field_name]).to_cls
    for name, field in fields.items():
        if name != field_name and isinstance(field, _HasOne) and field.to_cls is target:
            yield name, field


def _sync_has_one_change(
    repo: Repository,
    child_cls: type[Any],
    item: Any,
    change: str,
    replaced: Any,
    rows: _SavedRows,
    held: _HeldRows,
) -> None:
    """Write the ``change`` a ``_HasOne`` recorded: an add, an update or a delete.

    ``replaced`` is the stored child to delete, or ``None``. An ``item`` that an
    earlier field wrote is not written again.
    """
    if change == "ADDED":
        _persist_unless_written(repo, child_cls, item, held)
    elif change == "UPDATED":
        if replaced is not None:
            _replace_child(repo, child_cls, item, replaced, rows, held)
        elif not held.is_written(child_cls, item):
            # A prior save can clear the entity's ``is_changed`` flag after
            # ``_HasOne.__set__`` recorded the change in ``_temp_cache``.
            if not item.state_.is_changed:
                item.state_._mark_changed()
            repo._persist_child(child_cls, item)
    elif replaced is not None:  # "DELETED"
        _remove_with_descendants(repo, child_cls, replaced, rows)


def _persist_unless_written(
    repo: Repository,
    child_cls: type[Any],
    item: Any,
    held: _HeldRows,
) -> None:
    """Write ``item``, unless an earlier field of its parent wrote it."""
    if not held.is_written(child_cls, item):
        repo._persist_child(child_cls, item)


def _replace_child(
    repo: Repository,
    child_cls: type[Any],
    item: Any,
    replaced: Any,
    rows: _SavedRows,
    held: _HeldRows,
) -> None:
    """Delete the stored child ``replaced`` with the entities under it, and write ``item``.

    The row of ``item`` stays when ``item`` comes from inside ``replaced``.
    """
    if has_row(item):
        key = (child_cls, _identity_of(item))
        rows.kept.add(key)
        if _is_enclosed_in(replaced, key):
            # The row of ``item`` still refers to a row that the delete removes. The
            # flush writes the new link first, for a database that enforces the
            # foreign key.
            _persist_unless_written(repo, child_cls, item, held)
            repo._dao.flush()
            _remove_with_descendants(repo, child_cls, replaced, rows)
            return

    _remove_with_descendants(repo, child_cls, replaced, rows)
    if _identity_of(item) == _identity_of(replaced):
        _mark_deleted_children(repo, item, rows)
    _persist_unless_written(repo, child_cls, item, held)


def _stored_outside_field(entity: Any, field: _HasMany | _HasOne, child: Any) -> bool:
    """Return whether ``child`` is stored, unchanged, and not linked to ``entity`` by ``field``.

    A child with no attribute for the link counts as linked.
    """
    # A changed child can have a new link that no save has written, or a later edit.
    # The caller deletes its row, and the next save of its new parent inserts it.
    if child.state_.is_changed or not has_row(child):
        return False
    own = _identity_of(entity)
    # The link can hold the text form of the parent's identity.
    return str(getattr(child, field._linked_attribute(type(entity)), own)) != str(own)


def _refuse_partial_replacement(repo: Repository, item: Any) -> None:
    """Refuse a new ``_HasOne`` child while another ``_HasOne`` holds the stored child it replaces.

    Every loaded entity under ``item`` is checked, except the ones that
    ``_drop_loaded_children`` takes out.

    Raises:
        ValidationError: Two ``_HasOne`` fields of one entity hold a new object and a
            stored child of the same class and identity.
    """
    for entity in _tree_to_save(item):
        for name, field in association_fields(entity).items():
            new = entity.state_.fields_cache.get(name)
            if not isinstance(field, _HasOne) or not _is_new(new):
                continue
            # ``new`` can be an instance of a subclass, which has its own repository.
            child_cls = cast("type[Any]", field.to_cls)
            for other_name, _ in _has_one_beside(entity, name):
                if _holds_stored(repo, entity, other_name, child_cls, new):
                    raise _partial_replacement_error(
                        entity, name, other_name, child_cls, new
                    )


def _reject_children_inside_open_change(item: Any) -> None:
    """Raise ``IncorrectUsageError`` when the save of ``item`` would write or delete a child of another aggregate with an open change.

    A shallow copy holds the children of the aggregate it was copied from. The save
    of such a child raises too, but only after the row of ``item`` is written.
    """
    for entity in _tree_to_save(item):
        for name, field in association_fields(entity).items():
            # ``_HasOne`` and ``_HasMany`` are the only association fields.
            assert isinstance(field, (_HasMany, _HasOne))
            for child in _children_to_sync(entity, name, field):
                if child._root is not item:
                    _reject_save_inside_atomic_change(child)


def _children_to_sync(
    entity: Any, field_name: str, field: _HasMany | _HasOne
) -> Iterator[Any]:
    """Yield each child of one field whose own row the save of ``entity`` writes or deletes.

    The stored entities under a deleted child are left out. They have the same root
    as that child. The field is not loaded.
    """
    changes = entity._temp_cache.get(field_name)
    if isinstance(changes, HasManyChanges):
        # ``_sync_has_many`` writes a child in ``updated`` only when its flag is set.
        given = list(changes.added.values())
        removed = list(changes.removed.values())
    else:
        given = given_children(entity, field_name)
        old_value = changes.old_value if changes is not None else None
        removed = [old_value] if old_value is not None else []

    given_ids = {id(child) for child in given}
    for child in _loaded_children(entity, field_name):
        if id(child) in given_ids or child.state_.is_changed or not has_row(child):
            yield child
    for child in removed:
        if has_row(child) and not _stored_outside_field(entity, field, child):
            yield child


def _tree_to_save(entity: Any, *, replaces: bool = False) -> Iterator[Any]:
    """Yield ``entity`` and each loaded entity under it that ``_take_loaded_children`` leaves in place.

    ``replaces`` has the same meaning as in ``_take_loaded_children``.
    """
    yield entity
    for name, field in association_fields(entity).items():
        dropped = only_loaded(entity, name).values() if replaces else ()
        dropped_ids = {id(child) for child in dropped}
        removed = _removed_keys(entity, field)
        for child in _loaded_children(entity, name):
            if id(child) not in dropped_ids:
                yield from _tree_to_save(
                    child, replaces=_in_replacement(field, child, replaces, removed)
                )


def _removed_keys(entity: Any, field: Any) -> set[Any]:
    """Return the key of each stored child removed from ``field`` since the last save.

    The set is empty for a ``_HasOne``.
    """
    return _pending_removals(field, entity) if isinstance(field, _HasMany) else set()


def _in_replacement(field: Any, child: Any, replaces: bool, removed: set[Any]) -> bool:
    """Return whether ``child`` of ``field`` is a new child that can replace a stored one, or a new entity under one.

    A new ``_HasOne`` child always counts. A new ``_HasMany`` child counts when
    ``removed``, the keys from ``_removed_keys``, has its key. ``replaces`` is the
    answer for the parent of ``child``.
    """
    return _is_new(child) and (
        replaces or isinstance(field, _HasOne) or child_key(child) in removed
    )


def _holds_stored(
    repo: Repository, entity: Any, field_name: str, child_cls: type[Any], new: Any
) -> bool:
    """Return whether a ``_HasOne`` field of ``entity`` holds the stored ``child_cls`` with the identity of ``new``.

    On a new ``entity``, a child that the field only loaded does not count.
    """
    if entity.state_.is_new:
        # A read could load the child of the stored entity that ``entity`` replaces,
        # and the save deletes that child.
        children = given_children(entity, field_name)
    else:
        children = [getattr(entity, field_name)]
    return any(
        child is not None
        and has_row(child)
        and _identity_of(child) == _identity_of(new)
        and _row_exists(repo, child_cls, new)
        for child in children
    )


def _row_exists(repo: Repository, child_cls: type[Any], child: Any) -> bool:
    """Return whether the storage of ``child_cls`` has a row with the identity of ``child``."""
    # The flags cannot show this. A save that deletes a child held by two fields
    # marks one of the two loaded objects as deleted.
    dao = repo._domain.repository_for(child_cls)._dao
    return dao.exists({}, **{getattr(child, _ID_FIELD_NAME): _identity_of(child)})


def _partial_replacement_error(
    entity: Any, field_name: str, other_name: str, child_cls: type[Any], new: Any
) -> ValidationError:
    child = type(new).__name__
    message = (
        f"`{field_name}` holds a new {child} with the identity of the stored "
        f"{child_cls.__name__} that `{other_name}` holds on {type(entity).__name__}. "
        f"Assign the new {child} to both `{field_name}` and `{other_name}`, or set "
        f"`{other_name}` to `None`."
    )
    return ValidationError({field_name: [message]})


def _drop_loaded_children(repo: Repository, item: Any) -> None:
    """Take the loaded entities out of each new child under ``item`` that can replace a stored one.

    That is each new ``_HasOne`` child, and each new ``_HasMany`` child with the identity
    of a child removed from the same field. A new child can have the identity of the
    stored child it replaces. A read of a field that its constructor did not set then
    loads the entities enclosed in the stored child, and this save deletes them. An
    entity that a pending change records stays, because the caller gave it.

    A rollback puts the entities back on a provider that undoes the writes.

    Raises:
        ValidationError: An invariant fails without the entities. They are put back.
    """
    dropped = list(_take_loaded_children(item))
    if not dropped:
        return
    try:
        check_after(item._root if item._root is not None else item)
    except Exception:
        for entity, field_name, children in dropped:
            put_back_loaded(entity, field_name, children)
        raise
    for entity, field_name, children in dropped:
        current_uow._state_undo.record_loaded(
            repo._provider.name, entity, field_name, children
        )


def _take_loaded_children(
    entity: Any, *, replaces: bool = False
) -> Iterator[tuple[Any, str, dict[int, Any]]]:
    """Take the loaded children out, and yield ``(entity, field name, children)`` for each field that had any.

    ``replaces`` is true for a new entity that a ``_HasOne`` holds, for a new entity in
    a ``_HasMany`` with the identity of a child removed from that field, and for the
    new entities under either. Only loaded fields are followed.
    """
    for field_name, field in association_fields(entity).items():
        removed = _removed_keys(entity, field)
        if replaces and (children := take_loaded(entity, field_name)):
            yield entity, field_name, children
        held = entity.state_.fields_cache.get(field_name)
        for child in held if isinstance(held, list) else [held]:
            if child is not None:
                yield from _take_loaded_children(
                    child, replaces=_in_replacement(field, child, replaces, removed)
                )


def _mark_deleted_children(repo: Repository, item: Any, rows: _SavedRows) -> None:
    """Mark each stored entity given to a new ``item`` deleted when the save deleted its row.

    The save then inserts the entity when it reaches it. The new entities given to
    ``item`` are treated the same way. An entity that ``item`` only loaded stays
    deleted.
    """
    for field_name, field in association_fields(item).items():
        # Associations resolve ``to_cls`` to a class when the domain initializes.
        child_cls = cast("type[Any]", cast("_HasMany | _HasOne", field).to_cls)
        for child in given_children(item, field_name):
            if child.state_.is_new:
                _mark_deleted_children(repo, child, rows)
            elif has_row(child) and (child_cls, _identity_of(child)) in rows.deleted:
                current_uow._state_undo.record_flags(repo._provider.name, child)
                child.state_._mark_destroyed()


def _remove_with_descendants(
    repo: Repository,
    child_cls: type[Any],
    item: Any,
    rows: _SavedRows,
) -> None:
    """Delete ``item`` and every stored entity under it, each row after the rows under it.

    A row that ``rows`` holds as kept or deleted is skipped, and each deleted
    row's key is added to ``rows.deleted``.
    """
    key = (child_cls, _identity_of(item))
    if key in rows.kept or key in rows.deleted:
        return
    rows.deleted.add(key)

    # A child that was never stored has no row, and ``delete`` would raise.
    descendants = [
        (descendant_cls, descendant)
        for descendant_cls, descendant in _descendants_of(item)
        if descendant.state_.is_persisted
    ]
    for descendant_cls, descendant in descendants:
        _remove_with_descendants(repo, descendant_cls, descendant, rows)

    if descendants:
        # The generated models carry no foreign-key metadata, so the ORM cannot
        # order the deletes itself. Autoflush does not cover it either: when
        # the row is already in the session, ``delete`` loads it with no query,
        # and nothing flushes. The flush deletes the descendant rows before
        # the row that they refer to.
        repo._dao.flush()
    repo._remove_child(child_cls, item)


def _descendants_of(entity: Any) -> Iterator[tuple[type[Any], Any]]:
    """Yield ``(class, child)`` for each child of ``entity``, current or removed.

    A stored, unchanged child that its field does not link to ``entity`` is left out.
    A child held in both the field and the temp cache is yielded twice.
    """
    for field_name, field in association_fields(entity).items():
        # ``_HasOne`` and ``_HasMany`` are the only association fields.
        assert isinstance(field, (_HasMany, _HasOne))
        # Associations resolve ``to_cls`` to a class when the domain initializes.
        child_cls = cast("type[Any]", field.to_cls)
        for child in _children_in_field(entity, field_name, field):
            if child is not None and not _stored_outside_field(entity, field, child):
                yield child_cls, child


def _is_enclosed_in(entity: Any, key: tuple[type[Any], Any]) -> bool:
    """Return whether the child with the ``(class, identity)`` ``key`` is under ``entity``, at any depth.

    A child removed since the last save counts as under its old parent.
    """
    # A removed child can now hold its old parent, so the walk can meet a cycle.
    seen: set[tuple[type[Any], Any]] = set()
    pending = [entity]
    while pending:
        for child_cls, child in _descendants_of(pending.pop()):
            found = (child_cls, _identity_of(child))
            if found == key:
                return True
            if found not in seen:
                seen.add(found)
                pending.append(child)
    return False


def _children_in_field(
    entity: Any, field_name: str, field: _HasMany | _HasOne
) -> list[Any]:
    """Return the children one association field holds or has removed, ``None`` included.

    A removed or replaced child keeps its own children in its fields, and its
    temp cache holds the children removed from it.
    """
    cache = entity._temp_cache.get(field_name)
    if isinstance(field, _HasMany):
        children = list(getattr(entity, field_name))
        if isinstance(cache, HasManyChanges):
            children.extend(cache.removed.values())
        return children

    children = [getattr(entity, field_name)]
    if isinstance(cache, HasOneChanges):
        children.append(cache.old_value)
    return children


def _sync_grandchildren(
    repo: Repository,
    entity: Any,
    field_name: str,
    field: _HasMany | _HasOne,
    rows: _SavedRows,
) -> None:
    """Flush, then sync the children of each child in one association field.

    Does nothing when the child class has no association fields.
    """
    if not has_association_fields(cast("type[Any]", field.to_cls)):
        return

    # The flush writes this level's child rows in the transaction before any
    # grandchild insert refers to them.
    repo._dao.flush()
    if isinstance(field, _HasMany):
        for item in getattr(entity, field_name):
            repo._sync_children(item, rows)
    elif getattr(entity, field_name):
        repo._sync_children(getattr(entity, field_name), rows)


def _clear_caches(provider_name: str, cache_clears: list[tuple[Any, str]]) -> None:
    """Clear the association temp cache of each ``(entity, field_name)`` pair.

    The Unit of Work keeps a copy of each cache first, so a rollback can put
    it back.
    """
    for ent, fname in cache_clears:
        cache = ent._temp_cache.get(fname)
        if cache is not None:
            # ``_sync_children`` recorded each ``_HasMany`` tracker before its writes.
            if isinstance(cache, HasOneChanges):
                current_uow._state_undo.record_tracker(provider_name, ent, fname, cache)
            cache.clear()


def repository_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build a repository class from ``element_cls`` and its options."""
    # ``_derive_element_class`` refuses unknown options, so the internal flag
    # is popped first.
    auto_constructed = opts.pop("_auto_constructed", False)

    element_cls = _derive_element_class(element_cls, Repository, **opts)

    # The derived class is always a ``Repository`` subclass at runtime.
    # The cast lets mypy and pyright see ``meta_``.
    repository_cls = cast("type[Repository]", element_cls)

    if not repository_cls.meta_.part_of:
        raise IncorrectUsageError(
            f"Repository `{repository_cls.__name__}` should be associated with an Aggregate"
        )

    # Protean builds the repositories of child entities and projections
    # itself, so only a user-defined repository must name an aggregate. A
    # string ``part_of`` skips the check here. The ``ElementResolver`` matches
    # it only against registered aggregates. Validation then reports a
    # non-aggregate target as an unresolved reference.
    if (
        not auto_constructed
        and not isinstance(repository_cls.meta_.part_of, str)
        and not (
            isinstance(repository_cls.meta_.part_of, type)
            and issubclass(repository_cls.meta_.part_of, Aggregate)
        )
    ):
        raise IncorrectUsageError(
            f"Repository `{repository_cls.__name__}` can only be associated with an Aggregate"
        )

    # A string ``part_of`` is checked by ``domain.init()`` once it resolves.
    if not auto_constructed and isinstance(repository_cls.meta_.part_of, type):
        check_state_based_part_of(repository_cls, location="Domain.register")

    return element_cls


def check_state_based_part_of(repository_cls: Any, location: str) -> None:
    """Refuse a standard repository whose aggregate is event sourced.

    ``domain.repository_for()`` serves an event-sourced aggregate through an
    event-sourced repository, so a standard repository registered for one
    would never be used.

    Args:
        repository_cls: The registered repository class.
        location: The entry point reported on the error.

    Raises:
        IncorrectUsageError: When ``meta_.part_of`` is an event-sourced
            aggregate.
    """
    aggregate_cls = repository_cls.meta_.part_of
    if not aggregate_cls.meta_.is_event_sourced:
        return

    repository_name = repository_cls.__name__
    aggregate_name = aggregate_cls.__name__
    raise IncorrectUsageError(
        f"Repository `{repository_name}` cannot be associated with "
        f"`{aggregate_name}`, which is an event-sourced aggregate. "
        f"To add custom methods, declare "
        f"`class <Name>(EventSourcedRepository, part_of={aggregate_name})`.",
        code=DiagnosticCode.USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE,
        location=location,
    )

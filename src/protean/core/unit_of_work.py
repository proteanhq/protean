"""The Unit of Work and the steps of its commit."""

import logging
from collections import defaultdict
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, Self, cast

from protean.core.aggregate import _reject_save_inside_atomic_change
from protean.exceptions import (
    ConfigurationError,
    ExpectedVersionError,
    IncorrectUsageError,
    InvalidOperationError,
    TransactionError,
    ValidationError,
)
from protean.fields.tempdata import (
    HasManyChanges,
    HasOneChanges,
    _merge_has_many,
    _merge_has_one,
    _settle_has_many,
    put_back_loaded,
)
from protean.port.database import DatabaseCapabilities
from protean.utils import Processing
from protean.utils.globals import (
    _quiet_find_domain,
    _uow_context_stack,
    current_domain,
    g,
)
from protean.utils.processing import current_priority
from protean.utils.reflection import id_field
from protean.utils.sync_dispatch import dispatch_events_sync
from protean.utils.telemetry import (
    describe_exception,
    get_domain_metrics,
    set_span_error,
)

if TYPE_CHECKING:
    from protean.core.aggregate import Aggregate
    from protean.core.command import Command
    from protean.domain import Domain
    from protean.port.database import SessionProtocol
    from protean.utils.outbox import Outbox, OutboxRepository


class _UoWStack(Protocol):
    """Typed view of the context stack methods this module calls.

    It types the call sites without exposing the ``contextvars``-backed stack
    class of ``protean.utils.globals``.
    """

    @property
    def top(self) -> "UnitOfWork | None": ...

    def push(self, obj: "UnitOfWork") -> None: ...

    def pop(self) -> "UnitOfWork | None": ...


_uow_stack = cast(_UoWStack, _uow_context_stack)


def run_after_commit(callback: Callable[[], None]) -> None:
    """Run ``callback`` once the active transaction commits.

    With no UnitOfWork active, the callback runs at once, and its exception
    propagates to the caller. Otherwise it waits for the outermost UnitOfWork
    (a nested one is never on the stack) to commit, and is dropped if that
    transaction rolls back. A commit that stored an event-sourced aggregate's
    events on their own connection counts as committed even when its database
    commit then failed, so the callback runs. A waiting callback that raises
    an ``Exception`` is logged and does not fail the commit.
    """
    outermost = _uow_stack.top
    if outermost is None:
        callback()
    else:
        outermost._after_commit.append(callback)


logger = logging.getLogger(__name__)


class _Flags(NamedTuple):
    """The flags of one entity, as ``_EntityState`` holds them."""

    new: bool
    changed: bool
    destroyed: bool
    fact_event_due: bool
    changed_links: frozenset[str]


class _UndoMark(NamedTuple):
    """The records a ``_StateUndo`` held at one point of a transaction."""

    flags: dict[int, tuple[str, Any, _Flags]]
    last_saves: dict[int, tuple[str, Any, int]]
    versions: dict[int, tuple[str, Any, int]]
    # The flags and the last save number that each entity in ``flags`` had at the
    # mark. Its record has those from before its first save.
    states: dict[int, tuple[_Flags, int]]
    # Until the commit, every record before these lengths stays in its list.
    trackers: dict[tuple[int, str], int]
    fact_events: int
    loaded: int


class _StateUndo:
    """The state that the saves and claims in one transaction changed on the objects they wrote.

    Records are kept by provider, so a rollback restores only what a
    provider undid. Entities are keyed by object identity: two loaded copies
    of one row are two records.
    """

    def __init__(self) -> None:
        # Holding each object keeps it alive, so its ``id()`` is not reused.
        self._flags: dict[int, tuple[str, Any, _Flags]] = {}
        self._last_saves: dict[int, tuple[str, Any, int]] = {}
        self._versions: dict[int, tuple[str, Any, int]] = {}
        self._trackers: dict[
            tuple[int, str], tuple[str, Any, list[HasManyChanges | HasOneChanges]]
        ] = {}
        self._fact_events: list[tuple[str, Any, Any]] = []
        self._loaded: list[tuple[str, Any, str, dict[int, Any]]] = []

    def record_flags(self, provider_name: str, entity: Any) -> None:
        """Keep the flags and the last save number of ``entity`` from before its first save.

        The changed flag is kept true when ``entity`` was changed before any
        save, because the rollback undoes the write of that change. It is also
        kept true when a save in this transaction deleted ``entity`` before. The
        links that were the only change are kept with the flag.
        """
        state = entity.state_
        self._last_saves.setdefault(
            id(entity), (provider_name, entity, state.last_save)
        )
        _, _, kept = self._flags.setdefault(
            id(entity), (provider_name, entity, _flags_of(state))
        )
        self._flags[id(entity)] = (provider_name, entity, _with_edits(kept, state))

    def record_version(self, provider_name: str, aggregate: Any, version: int) -> None:
        """Keep the ``version`` that ``aggregate`` had before this transaction.

        The first record of an aggregate stays.
        """
        self._versions.setdefault(id(aggregate), (provider_name, aggregate, version))

    def record_tracker(
        self,
        provider_name: str,
        entity: Any,
        field_name: str,
        tracker: HasManyChanges | HasOneChanges,
    ) -> None:
        """Keep a copy of ``tracker`` before a save writes or clears it."""
        _, _, copies = self._trackers.setdefault(
            (id(entity), field_name), (provider_name, entity, [])
        )
        copies.append(tracker.copy())

    def record_fact_event(self, provider_name: str, aggregate: Any, event: Any) -> None:
        self._fact_events.append((provider_name, aggregate, event))

    def record_loaded(
        self,
        provider_name: str,
        entity: Any,
        field_name: str,
        children: dict[int, Any],
    ) -> None:
        """Keep the ``children`` that ``take_loaded`` took out of a field."""
        self._loaded.append((provider_name, entity, field_name, children))

    def mark(self) -> _UndoMark:
        """Return a mark of the records, which ``return_to`` takes back."""
        return _UndoMark(
            dict(self._flags),
            dict(self._last_saves),
            dict(self._versions),
            {
                key: (_flags_of(entity.state_), entity.state_.last_save)
                for key, (_, entity, _) in self._flags.items()
            },
            {key: len(copies) for key, (_, _, copies) in self._trackers.items()},
            len(self._fact_events),
            len(self._loaded),
        )

    def return_to(
        self, mark: _UndoMark, provider_name: str, restored: Collection[int]
    ) -> None:
        """Undo on each object what the saves on ``provider_name`` since ``mark`` changed.

        The records of ``provider_name`` go back to ``mark``. ``restored`` holds
        the ``id()`` of each entity that the caller restores itself.
        """
        self._since(mark, restored).restore(lambda name: name == provider_name)

        self._flags = _returned(self._flags, mark.flags, provider_name)
        self._last_saves = _returned(self._last_saves, mark.last_saves, provider_name)
        self._versions = _returned(self._versions, mark.versions, provider_name)
        for key, (name, _, copies) in list(self._trackers.items()):
            if name == provider_name:
                del copies[mark.trackers.get(key, 0) :]
                if not copies:
                    del self._trackers[key]
        self._fact_events[mark.fact_events :] = [
            record
            for record in self._fact_events[mark.fact_events :]
            if record[0] != provider_name
        ]
        self._loaded[mark.loaded :] = [
            record
            for record in self._loaded[mark.loaded :]
            if record[0] != provider_name
        ]

    def _since(self, mark: _UndoMark, left_out: Collection[int]) -> "_StateUndo":
        """Return the records made since ``mark``, without the entities in ``left_out``.

        ``left_out`` holds the ``id()`` of each entity.
        """
        since = _StateUndo()
        for key, record in self._flags.items():
            # ``record_flags`` always stores a new tuple. An entity with the tuple of
            # the mark had no save here since, and a save outside the Unit of Work
            # can have committed its row.
            if key not in left_out and record is not mark.flags.get(key):
                provider_name, entity, _ = record
                flags, last_save = self._state_before_saves_since(mark, key)
                since._flags[key] = (provider_name, entity, flags)
                since._last_saves[key] = (provider_name, entity, last_save)
        # A repeat save leaves the version as it is, so an earlier record has
        # nothing to put back.
        since._versions = {
            key: record
            for key, record in self._versions.items()
            if key not in mark.versions and key not in left_out
        }
        for tracker_key, (provider_name, entity, copies) in self._trackers.items():
            newer = copies[mark.trackers.get(tracker_key, 0) :]
            if newer and id(entity) not in left_out:
                since._trackers[tracker_key] = (provider_name, entity, newer)
        since._fact_events = [
            record
            for record in self._fact_events[mark.fact_events :]
            if id(record[1]) not in left_out
        ]
        since._loaded = [
            record
            for record in self._loaded[mark.loaded :]
            if id(record[1]) not in left_out
        ]
        return since

    def _state_before_saves_since(
        self, mark: _UndoMark, key: int
    ) -> tuple[_Flags, int]:
        """Return the flags and the last save number to put back on the entity ``key``."""
        _, entity, flags = self._flags[key]
        if key not in mark.states:
            return flags, self._last_saves[key][2]
        flags, last_save = mark.states[key]
        if entity.state_.last_save != last_save:
            # The entity can hold values that the undone save wrote. A destroyed
            # entity has no changed flag.
            flags = flags._replace(
                changed=not flags.destroyed, changed_links=frozenset()
            )
        return flags, last_save

    def drop(self, provider_name: str) -> None:
        """Forget the records of ``provider_name``, whose writes are committed."""
        self._flags = _without_provider(self._flags, provider_name)
        self._last_saves = _without_provider(self._last_saves, provider_name)
        self._versions = _without_provider(self._versions, provider_name)
        self._trackers = _without_provider(self._trackers, provider_name)
        self._fact_events = [
            record for record in self._fact_events if record[0] != provider_name
        ]
        self._loaded = [record for record in self._loaded if record[0] != provider_name]

    def restore(self, undone: Callable[[str], bool]) -> None:
        """Put back the recorded state of each provider for which ``undone`` is true.

        The flags go back first, because merging a tracker reads them.
        """
        self._restore_flags(undone)
        self._restore_trackers(undone)

        for provider_name, aggregate, version in self._versions.values():
            if undone(provider_name):
                aggregate._version = version
                aggregate._next_version = version + 1

        for provider_name, entity, field_name, children in self._loaded:
            if undone(provider_name):
                put_back_loaded(entity, field_name, children)

        for provider_name, aggregate, event in self._fact_events:
            if undone(provider_name):
                aggregate._events[:] = [e for e in aggregate._events if e is not event]

    def _restore_flags(self, undone: Callable[[str], bool]) -> None:
        for provider_name, entity, flags in self._flags.values():
            if undone(provider_name):
                state = entity.state_
                # A change made after the last save is still to be written.
                merged = _with_edits(flags, state)
                state._changed = merged.changed and not merged.new
                # An insert writes every column, and ``changed_links`` would make the
                # next save look for the row that the rollback removed.
                state.changed_links = (
                    frozenset() if merged.new else merged.changed_links
                )
                state._new, state._destroyed = merged.new, merged.destroyed
                state.fact_event_due = merged.fact_event_due
                state.rollbacks += 1
        for provider_name, entity, last_save in self._last_saves.values():
            if undone(provider_name):
                entity.state_.last_save = last_save

    def _restore_trackers(self, undone: Callable[[str], bool]) -> None:
        # Every tracker is merged before one is settled, because settling a tracker
        # reads the trackers of the children.
        for (_, field_name), (provider_name, entity, copies) in self._trackers.items():
            if undone(provider_name):
                _restore_tracker(entity, field_name, copies)
                entity.state_.rollbacks += 1

        for (_, field_name), (provider_name, entity, _) in self._trackers.items():
            changes = entity._temp_cache.get(field_name)
            if undone(provider_name) and isinstance(changes, HasManyChanges):
                _settle_has_many(entity, field_name, changes)


def _without_provider[K, R: tuple[Any, ...]](
    records: dict[K, R], provider_name: str
) -> dict[K, R]:
    """Return ``records`` without those whose first item is ``provider_name``."""
    return {
        key: record for key, record in records.items() if record[0] != provider_name
    }


def _returned[K, R: tuple[Any, ...]](
    records: dict[K, R], marked: dict[K, R], provider_name: str
) -> dict[K, R]:
    """Return ``records`` with those of ``provider_name`` taken from ``marked``."""
    back = {key: record for key, record in marked.items() if record[0] == provider_name}
    return _without_provider(records, provider_name) | back


def _flags_of(state: Any) -> _Flags:
    return _Flags(
        state._new,
        state._changed,
        state._destroyed,
        state.fact_event_due,
        state.changed_links,
    )


def _with_edits(flags: _Flags, state: Any) -> _Flags:
    """Return ``flags`` with the edits that ``state`` can hold added.

    ``changed_links`` stays set only while both sides changed nothing but links.
    """
    if not _can_hold_edits(state, flags.destroyed):
        return flags
    links: frozenset[str] = state.changed_links
    if flags.changed:
        only_links = bool(flags.changed_links) and bool(links)
        links = flags.changed_links | links if only_links else frozenset()
    return flags._replace(changed=True, changed_links=links)


def _can_hold_edits(state: Any, was_destroyed: bool) -> bool:
    """Return whether an entity can hold an edit that no save has written.

    ``was_destroyed`` is the destroyed flag from before the transaction.
    """
    # An edit of a destroyed entity sets no changed flag.
    return state._changed or (state._destroyed and not was_destroyed)


def _restore_tracker(
    entity: Any, field_name: str, copies: list[HasManyChanges | HasOneChanges]
) -> None:
    """Merge ``copies`` and then the tracker ``entity`` holds now into that tracker.

    ``copies`` runs from the oldest to the newest. A change made after the save in
    the same transaction is kept.
    """
    current = entity._temp_cache.setdefault(field_name, type(copies[0])())
    merged = copies[0]
    for newer in [*copies[1:], current]:
        if isinstance(merged, HasManyChanges):
            merged = _merge_has_many(merged, cast(HasManyChanges, newer))
        else:
            merged = _merge_has_one(
                merged, cast(HasOneChanges, newer), getattr(entity, field_name)
            )
    for slot in type(merged).__slots__:
        setattr(current, slot, getattr(merged, slot))


class UnitOfWork:
    """Transaction boundary for persistence operations.

    One UnitOfWork is one database transaction (ADR-0027). Use it as a
    context manager. The changes made inside the block commit together when the
    block ends, and roll back together when it raises::

        with UnitOfWork():
            repo = domain.repository_for(Order)
            order = repo.get(order_id)
            order.confirm()
            repo.add(order)

    Command handlers and the ``@use_case`` decorator run inside a UnitOfWork
    of their own, so an explicit one usually appears only in application
    services and scripts.

    A UnitOfWork started while another of the same domain is active on the
    same context joins the outermost one. Every write, read and event goes to the outermost
    UnitOfWork, and only that one commits or rolls back. A rollback in a nested
    UnitOfWork rolls back the whole transaction. There are no savepoints. An
    inner UnitOfWork cannot commit on its own. A commit of the outermost
    UnitOfWork then rolls back and raises. It raises the exception that failed
    the nested UnitOfWork, or ``TransactionError`` when the nested one called
    ``rollback()`` without an exception. To coordinate several aggregates, use
    domain events. Events reach the outbox in the same commit. The outbox
    delivers them only after the transaction commits (ADR-0015).

    Within one transaction, a second read of an aggregate returns the instance
    already loaded. On commit, the events raised on aggregates saved through
    ``add()`` are written to the outbox and dispatched to brokers and the event
    store. Events raised on an aggregate that was only read are not persisted.
    The commit also writes an outbox row for each command submitted inside the
    block that the server reads from the broker. A rollback drops these rows.

    In a domain with ``command_processing = "sync"``,
    ``domain.process(command, asynchronous=True)`` inside the block stores the
    command at once. The command is handled after the block commits, in its
    own UnitOfWork. A ``sql`` event store that shares the ``default`` database
    stores it at the commit instead. A rollback then discards it. The deferred
    commands run in the order they were processed, after the sync event
    handlers of this commit. When this UnitOfWork commits inside a sync event
    handler, its events wait for the dispatch already running. Its deferred
    commands then run before the handlers of those events. A command that a
    sync event handler defers belongs to the handler's own UnitOfWork. It runs
    before the deferred commands of the UnitOfWork that raised the event. A
    rollback means they never run.

    ``commit()`` and ``rollback()`` run under the domain context the
    UnitOfWork started in, and raise ``TransactionError`` under another
    domain's context.

    A UnitOfWork holds the work of one domain. While it is active, starting a
    UnitOfWork under another domain's context raises ``TransactionError``, and
    so does a read or write through another domain's repository.
    """

    def __init__(self) -> None:
        self.domain = current_domain
        self._in_progress = False

        self._sessions: dict[str, SessionProtocol] = {}
        self._messages_to_dispatch: list[tuple[str, dict[str, Any], str | None]] = []
        # One instance per aggregate for the whole transaction, keyed by
        # provider and then by aggregate class and id. A read of an aggregate
        # already here returns this instance, so its versions and event
        # position never have to be reconciled across copies.
        self._identity_map: defaultdict[str, dict[tuple[type, Any], Any]] = defaultdict(
            dict
        )
        # The identity-map entries that were saved, by provider, class and id.
        self._saved: set[tuple[str, type, Any]] = set()
        # Each aggregate that a save wrote, and each one already held that a native
        # claim took, by provider, in the order of the writes. Of the ones listed
        # since it started, a refused native claim restores those that the Unit of
        # Work already held at the start.
        self._written_aggregates: defaultdict[str, list[Aggregate]] = defaultdict(list)
        # The entity classes written through a DAO in this transaction, by
        # provider. A read opens the same session as a write, so the sessions
        # alone do not show whether the transaction changed a database.
        self._written: defaultdict[str, set[type]] = defaultdict(set)
        # Identifies the transaction in progress. A UnitOfWork can be started
        # again after it ends, so the object alone does not.
        self._transaction: object | None = None
        # The domain active when the transaction started. ``domain`` follows
        # the domain context, so it cannot tell which domain's databases this
        # transaction writes to once another domain's context is pushed.
        self._started_in: Domain | None = None

        # ``_nested`` marks a UnitOfWork started while another of the same domain
        # is active on this context. Such a UnitOfWork joins the outer
        # transaction (see ``start``). A nested rollback sets ``_rollback_only`` on the outermost
        # UnitOfWork, and the whole transaction then rolls back.
        # ``_rollback_cause`` keeps the first exception that failed a nested
        # UnitOfWork. The outermost commit raises it for the caller.
        self._nested = False
        self._rollback_only = False
        self._rollback_cause: BaseException | None = None

        # Work that must happen only once this transaction commits (see
        # ``run_after_commit``). A rollback discards it.
        self._after_commit: list[Callable[[], None]] = []

        # Work that must happen only once this transaction has committed and
        # sent every message it queued. A failed send skips it, and a rollback
        # discards it.
        self._after_publish: list[Callable[[], None]] = []

        # Writes that must join this transaction at commit, after the
        # aggregate events go to the event store and before the outbox rows
        # are saved.
        # A shared SQL event store registers one here to insert the messages it
        # held. A rollback discards them.
        self._before_commit: list[Callable[[], None]] = []

        # Commands processed with ``asynchronous=True`` inside this transaction
        # in a sync domain. Each runs once this transaction has committed, in
        # its own UnitOfWork. A rollback discards them.
        self._deferred_commands: list[Callable[[], None]] = []

        # Commands processed inside this transaction that the engine reads from
        # the broker. The commit saves an outbox row for each. A rollback
        # discards them.
        self._queued_commands: list[Command] = []

        # The provider whose outbox gets each queued command's row, by command
        # id.
        self._queued_command_providers: dict[str, str] = {}

        # The providers whose session this commit has committed. One database can
        # commit before another fails, and its rows are then not saved again.
        self._committed_providers: set[str] = set()

        # The ids of the commands whose rows could not be saved although the
        # commit stands. The after-commit callbacks then leave their idempotency
        # keys unrecorded, so a repeat of the key submits the command again.
        self._lost_command_ids: set[str] = set()

        # Results of commands processed inside this transaction, by idempotency
        # key, with None for a deferred command. Their keys reach the
        # idempotency store only on commit, so a repeat of the same key before
        # then is caught here instead.
        self._pending_idempotency_results: dict[str, Any] = {}

        # ``(schema, identifier)`` of each row written by ``save_if_absent``
        # that the latest commit dropped, because another writer committed a
        # row with the same unique key first. Only sessions that stage such
        # rows (in-memory) report drops. Unlike the state above, it outlives
        # the commit, so the caller can read it after the block.
        self._dropped_rows: set[tuple[str, Any]] = set()

        # The entity flags, change trackers and fact events that the saves in
        # this transaction changed. On a provider that undoes the writes, a
        # rollback puts them back, so the same objects can be saved again.
        self._state_undo = _StateUndo()

    @property
    def in_progress(self) -> bool:
        """Whether this UnitOfWork has started and not yet committed or rolled back."""
        return self._in_progress

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        # Checked before the commit or rollback below, so the UnitOfWork stays
        # in progress and on the stack. The ``finally`` reset would otherwise
        # end it while it stays on the stack.
        if self._in_progress:
            self._reject_other_domain("commit" if exc_type is None else "roll back")

        if exc_type is not None:
            self._roll_back_on_exit(exc_val)
            return False

        try:
            self.commit()
        except Exception:
            # A doomed commit has already rolled back. A second rollback would
            # raise InvalidOperationError and hide the real error.
            if self._in_progress:
                self.rollback()
            raise
        finally:
            self._reset()

        return None

    @staticmethod
    def _identity_key(aggregate: Any) -> tuple[type, Any]:
        id_f = id_field(aggregate)
        assert id_f is not None
        assert id_f.field_name is not None
        return type(aggregate), getattr(aggregate, id_f.field_name)

    def _tracked_instance(
        self, aggregate_cls: "type[Aggregate]", identifier: Any
    ) -> "Aggregate | None":
        provider_map = self._identity_map.get(aggregate_cls.meta_.database, {})
        return provider_map.get((aggregate_cls, identifier))

    def _tracked_instances(self, aggregate_cls: "type[Aggregate]") -> "list[Aggregate]":
        provider_map = self._identity_map.get(aggregate_cls.meta_.database, {})
        return [item for (cls, _), item in provider_map.items() if cls is aggregate_cls]

    def _add_to_identity_map(self, aggregate: Any, saved: bool = False) -> None:
        provider_name = aggregate.meta_.database
        key = self._identity_key(aggregate)
        self._identity_map[provider_name][key] = aggregate
        if saved:
            self._saved.add((provider_name, *key))
            self._written_aggregates[provider_name].append(aggregate)
            # An event-sourced aggregate moves its version with each event.
            if not aggregate.meta_.is_event_sourced:
                # A save leaves ``_next_version`` as it is until the commit.
                self._state_undo.record_version(
                    provider_name, aggregate, aggregate._next_version - 1
                )

    @contextmanager
    def _undo_tracking_on_failure(self, provider_name: str) -> Iterator[None]:
        """Restore the tracked and the saved aggregates of ``provider_name`` when the block raises.

        A later load then reads an aggregate that the block loaded from the
        store again. Another provider keeps its writes, so its aggregates stay
        tracked and saved.
        """
        tracked = dict(self._identity_map[provider_name])
        saved = {key for key in self._saved if key[0] == provider_name}
        try:
            yield
        except BaseException:
            self._identity_map[provider_name] = tracked
            self._saved = saved | {
                key for key in self._saved if key[0] != provider_name
            }
            raise

    def _record_write(self, provider_name: str, entity_cls: type) -> None:
        """Record that a DAO wrote an ``entity_cls`` row on this transaction's ``provider_name`` session."""
        self._written[provider_name].add(entity_cls)

    def _written_classes(self, provider_name: str) -> frozenset[type]:
        """Return the entity classes that DAOs wrote on ``provider_name`` in this transaction."""
        return frozenset(self._written.get(provider_name, ()))

    @contextmanager
    def _undo_write_records_on_failure(
        self, provider_name: str, before: Collection[type]
    ) -> Iterator[None]:
        """Put the recorded writes of ``provider_name`` back to ``before`` when the block raises.

        Use it around a block whose savepoint undoes every write since ``before``.
        """
        try:
            yield
        except BaseException:
            # The outbox row of a queued command can go to any provider that has an
            # entry here, even an empty one.
            self._written.pop(provider_name, None)
            if before:
                self._written[provider_name] = set(before)
            raise

    def _items_to_commit(self) -> list[tuple[str, Any]]:
        """Return the instances whose events this transaction commits, with their providers.

        An aggregate counts only once ``add()`` has saved it in this
        transaction. A read alone does not persist the events raised on it.
        ``add()`` alone saves a state-based aggregate's field changes. Saving
        its events without ``add()`` would store an event without the change
        it records. An event-sourced aggregate's events are its state.
        ``add()`` raises its fact event.
        """
        return [
            (provider_name, item)
            for provider_name, identity_map in self._identity_map.items()
            for key, item in identity_map.items()
            if (provider_name, *key) in self._saved
        ]

    def _reject_items_inside_atomic_change(self) -> None:
        """Raise ``IncorrectUsageError`` when an aggregate to commit is inside an open ``atomic_change`` block or write.

        ``_reject_save_inside_atomic_change`` says when a write is open.
        """
        # Committing it would store the events raised inside the block or write
        # before its last check runs.
        for _, item in self._items_to_commit():
            _reject_save_inside_atomic_change(item)

    def _event_sourced_items_with_events(self) -> list[Any]:
        return [
            item
            for _, item in self._items_to_commit()
            if item.meta_.is_event_sourced and item._events
        ]

    def _appends_events_outside(self) -> bool:
        """Return whether this commit appends events to a store outside its transaction.

        Call it while this UnitOfWork is the top of the stack. A ``sql`` event
        store that shares ``default`` joins only the UnitOfWork it finds there.
        """
        return (
            bool(self._event_sourced_items_with_events())
            and current_domain.event_store._appends_outside_uow()
        )

    def _reject_writes_beside_appended_events(self) -> None:
        """Raise ``IncorrectUsageError`` when a DAO wrote on this transaction's sessions."""
        # The event store commits the append on its own connection. A failed
        # database commit would then keep the events and lose these writes, and
        # the commit could not tell the caller whether the command happened.
        written = {cls for classes in self._written.values() for cls in classes}
        if not written:
            return

        aggregates = sorted(
            {type(item).__name__ for item in self._event_sourced_items_with_events()}
        )
        # A module-level import is circular: the repository module imports this one.
        from protean.utils.consume_idempotency import ProcessedMessage  # noqa: PLC0415

        writes = sorted(
            "the processed-message marker of an `idempotent=True` handler"
            if issubclass(cls, ProcessedMessage)
            else _describe_write(cls)
            for cls in written
        )
        message = (
            f"Event-sourced aggregate {', '.join(f'`{name}`' for name in aggregates)} "
            "cannot commit in the same Unit of Work as other database writes: "
            f"{', '.join(writes)}. The event store commits its append on its own "
            "connection, so a failed database commit would keep the events and "
            "lose these writes. Commit each change in its own Unit of Work, and "
            "connect them with domain events."
        )
        if any(issubclass(cls, ProcessedMessage) for cls in written):
            message += (
                " The processed-message marker comes from a handler with "
                "`idempotent=True` that processes the command synchronously. "
                "Drop `idempotent=True` and pass the handler's name and the "
                "broker message's id as the command's `idempotency_key` instead."
            )
        raise IncorrectUsageError(message)

    def _gather_events(self) -> defaultdict[str, list[Any]]:
        all_events: defaultdict[str, list[Any]] = defaultdict(list)
        for provider, item in self._items_to_commit():
            if item._events:
                all_events[provider].extend(item._events)
        return all_events

    def _clear_events_from_items(self) -> None:
        for _, item in self._items_to_commit():
            item._events = []

    def _state_based_items(self) -> list[tuple[str, Any]]:
        return [
            (provider_name, item)
            for provider_name, identity_map in self._identity_map.items()
            for key, item in identity_map.items()
            if (provider_name, *key) in self._saved and not item.meta_.is_event_sourced
        ]

    def _advance_next_versions(self, provider_name: str) -> None:
        """Move each aggregate saved through ``provider_name`` past the committed version.

        A later save of the same instance then writes a new version, and its
        events get new ids, as they would after a reload.
        """
        for item_provider, item in self._state_based_items():
            if item_provider == provider_name:
                item._next_version = item._version + 1

    def _advance_kept_versions(self) -> None:
        """Move each saved aggregate past its stored version where a rollback keeps the write.

        A provider without transactions has already kept the write, so its
        aggregates advance as they would on commit. ``_StateUndo`` puts back
        the versions of the other aggregates.
        """
        for provider_name, item in self._state_based_items():
            if not self._undoes_writes(provider_name):
                item._next_version = item._version + 1

    def _undoes_writes(self, provider_name: str) -> bool:
        """Return whether a rollback undoes the writes made through ``provider_name``."""
        capabilities = self.domain.databases[provider_name].capabilities
        return (
            DatabaseCapabilities.TRANSACTIONS in capabilities
            or DatabaseCapabilities.SIMULATED_TRANSACTIONS in capabilities
        )

    def _roll_back_on_exit(self, exc_val: BaseException | None) -> None:
        # An explicit commit or rollback inside the block may have ended the
        # transaction already. A second rollback would raise
        # InvalidOperationError and hide the exception in flight. A
        # participant that has ended does not doom the transaction here, so
        # its exception is not the cause either.
        if not self._in_progress:
            return
        if self._nested:
            outermost = _uow_stack.top
            if outermost is not None and outermost._rollback_cause is None:
                outermost._rollback_cause = exc_val
        self.rollback()

    def start(self) -> None:
        """Begin the transaction and push this UnitOfWork onto the context stack.

        Opens no session and no database connection. The session, and on
        SQLAlchemy the ``BEGIN``, starts at the first repository access. A
        handler method that reaches no repository runs no transaction and holds
        no pooled connection (see ADR-0031).

        When another UnitOfWork of the same domain is already active on this
        context, this one joins it and is not pushed onto the stack. ``current_uow`` stays the
        outermost UnitOfWork, and this one's ``commit`` and ``rollback`` defer
        to it.

        Raises:
            TransactionError: If the active UnitOfWork started in another
                domain. This UnitOfWork does not start.
        """
        outermost = _uow_stack.top
        if outermost is not None:
            outermost._reject_work_of(_quiet_find_domain())

        # A UnitOfWork can be reused. Every start sets these flags again.
        # Without the reset, a UnitOfWork used as nested and then reused as the
        # outermost would keep ``_nested=True``. Its commit would then drop the
        # transaction, and the UnitOfWork would stay on the context stack.
        self._nested = outermost is not None
        self._rollback_only = False
        self._rollback_cause = None
        self._dropped_rows = set()
        self._in_progress = True

        if outermost is not None:
            self._started_in = outermost._started_in
            return

        self._transaction = object()
        self._started_in = _quiet_find_domain()

        for provider_name, provider in self.domain.databases.items():
            if DatabaseCapabilities.TRANSACTIONS not in provider.capabilities:
                if DatabaseCapabilities.SIMULATED_TRANSACTIONS in provider.capabilities:
                    logger.debug(
                        "Provider '%s' uses simulated transactions. "
                        "Commit and rollback hold only within this process; "
                        "nothing is durable.",
                        provider_name,
                    )
                else:
                    logger.warning(
                        "Provider '%s' does not support transactions. "
                        "UoW will manage identity map and events "
                        "but commit/rollback are not atomic.",
                        provider_name,
                    )

        # Open no session or connection here. ADR-0031 relies on a handler
        # method that reaches no repository holding no pooled connection.
        self._in_progress = True
        _uow_stack.push(self)

    def commit(self) -> None:
        """Commit all changes, persist outbox messages, and dispatch events.

        When an event-sourced aggregate's events are appended to a store that
        commits on its own connection, the stored append is the commit's
        success. A later failure of the before-commit hooks, the outbox save or
        the database commit is logged as ``uow.commit_failed``, the sessions
        are rolled back, and the commit continues without raising.

        Raises:
            ExpectedVersionError: On optimistic concurrency conflict.
            TransactionError: If the underlying database commit fails, or if a
                nested UnitOfWork called ``rollback()`` without an exception.
                The transaction is rolled back first. Also raised before any
                step when another domain's context is active. Nothing is
                committed or rolled back, and the UnitOfWork stays in
                progress. Also raised after the commit, when a synchronously
                dispatched event handler or a deferred command fails.
            BaseException: The exception that failed a nested UnitOfWork, when
                one did. The transaction is rolled back first.
            IncorrectUsageError: An aggregate saved in this transaction is
                inside an open ``atomic_change`` block. Also raised inside a
                ``pre`` or ``post`` invariant that a field assignment or a
                change to a child list of that aggregate runs, and inside a
                ``post`` invariant that runs when an ``atomic_change`` block
                ends. Also raised when
                an event-sourced aggregate's events would be appended to a store
                that commits on its own connection while another database write
                ran in this transaction, or beside a state-based aggregate's
                events. No session is committed, no event of the saved
                aggregates is appended, and the UnitOfWork stays in progress.
        """
        logger.debug("uow.committing", extra={"uow_id": id(self)})
        if not self._in_progress:
            raise InvalidOperationError("UnitOfWork is not in progress")

        self._reject_other_domain("commit")

        if self._nested:
            # The outermost UnitOfWork commits for a nested one. A nested
            # UnitOfWork holds no state, and the reset keeps its reuse safe.
            self._reset()
            return

        if self._rollback_only:
            # A nested UnitOfWork rolled back. Nothing is persisted or
            # dispatched. ``rollback()`` clears the cause, so it is read first.
            cause = self._rollback_cause
            self.rollback()
            if cause is not None:
                raise cause
            raise TransactionError(
                "The transaction was marked rollback-only because a nested "
                "UnitOfWork rolled back, so it was rolled back instead of committed."
            )

        self._reject_items_inside_atomic_change()

        events_outside = self._appends_events_outside()
        if events_outside:
            self._reject_writes_beside_appended_events()

        tracer = self.domain.tracer

        with tracer.start_as_current_span(
            "protean.uow.commit",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            _set_message_ids_on_span(span)
            self._do_commit(span, events_outside)

    def _run_before_commit(self) -> None:
        """Run every pre-commit callback in the order registered.

        An exception propagates, so every session rolls back. The commit fails
        unless a store outside the sessions already wrote an event-sourced
        aggregate's events, and those events stay written.
        """
        # Index the list instead of iterating it, so a callback registered by
        # an earlier one still runs.
        index = 0
        while index < len(self._before_commit):
            self._before_commit[index]()
            index += 1

    def _run_after_commit(self) -> None:
        """Run every after-commit callback, logging each ``Exception`` it raises."""
        for callback in self._after_commit:
            # The commit has stored its writes by now, or only its events when
            # the database commit failed after the append. A raising callback
            # cannot undo them. Failing the commit would only skip publishing
            # and event dispatch for those writes.
            try:
                callback()
            except Exception:
                logger.exception("uow.after_commit_callback_failed")

    def _run_after_publish(self) -> None:
        """Run every after-publish callback, logging each ``Exception`` it raises."""
        for callback in self._after_publish:
            # The messages are already sent. Failing the commit would only skip
            # the event dispatch and the deferred commands.
            try:
                callback()
            except Exception:
                logger.exception("uow.after_publish_callback_failed")

    def _do_commit(self, span: Any, events_outside: bool) -> None:
        all_events = self._gather_events()

        _record_events_raised(all_events)

        total_events = sum(len(events) for events in all_events.values())
        span.set_attribute("protean.uow.event_count", total_events)

        _warn_multiple_aggregate_types(self)

        # Building the rows runs their pre-persist hooks, which stamp
        # timestamps. A raising hook then fails the commit before anything is
        # appended. The rows are saved after the event-store append below.
        outbox_rows = _build_outbox_rows(self, all_events)

        # Building the outbox rows can open sessions, so the count comes after.
        span.set_attribute("protean.uow.session_count", len(self._sessions))

        try:
            # Append events to the event store FIRST, while this UnitOfWork is
            # still the active context. An event store that writes outside this
            # transaction is then the durable anchor of the commit: a crash
            # before the relational commit leaves the events durable, and
            # reconciliation rebuilds the outbox rows of event-sourced
            # aggregates' events, rather than leaving the store missing a
            # committed event. See ADR-0015.
            #
            # The memory and message-db event stores, and a sql event store on
            # its own database, write the append directly, outside this
            # transaction. A sql event store that shares the ``default``
            # database holds the appends and writes them in the pre-commit
            # callbacks, inside this transaction. Either way, a genuine
            # optimistic-concurrency conflict raises and is re-driven by the
            # handler-level version retry, which reloads the aggregate cleanly.
            #
            # The append also runs before the outbox rows are saved. Outbox rows
            # carry the event's message id, which for an event-sourced aggregate
            # is keyed on the stream and version. A stale writer reuses the
            # winner's ids, so saving its rows first would hit the outbox unique
            # check (on autoflush, or in the in-memory provider) before the
            # append could report the real conflict as ExpectedVersionError.
            #
            # Flush the relational sessions before the append, so a stale
            # version-guarded UPDATE on a state-based aggregate fails here,
            # before any event is durable, and not on the outbox save's
            # autoflush after the append.
            _flush_sessions(self)
            _append_events(all_events)
            try:
                self._run_before_commit()
                _save_outbox_rows(outbox_rows)
                _commit_sessions(self)
            except Exception as exc:
                # Events stored outside this transaction are the command's
                # success (ADR-0015). Raising would let a retry apply the
                # command a second time.
                if not events_outside:
                    raise
                self._drop_failed_commit(exc)

            self._run_post_commit_work(span, all_events)

            self._clear_events_from_items()

            _record_commit_success(self, total_events)

            logger.debug("uow.commit_successful")
        except TransactionError:
            # Raised for a failed sync dispatch or deferred command above,
            # already logged and wrapped. The generic handler below would wrap
            # it a second time.
            raise
        except ExpectedVersionError as exc:
            # Some adapters raise ExpectedVersionError on this commit's own
            # write. The in-memory provider raises it in its compare-and-set
            # commit. The memory, Message DB and sql event stores raise it on a
            # wrong expected version. ``SADatabase.flush`` and
            # ``SADatabase.commit`` translate SQLAlchemy's version conflict to
            # it. This clause passes it unchanged to the version retry. The
            # generic handler below would wrap it in TransactionError.
            logger.exception("uow.commit_failed")
            set_span_error(span, exc)
            raise
        except ConfigurationError as exc:
            # A misconfigured event raises ConfigurationError, which reaches
            # the caller unwrapped.
            set_span_error(span, exc)
            raise
        except Exception as exc:
            logger.exception("uow.commit_failed")
            set_span_error(span, exc)
            raise self._transaction_error(exc, all_events) from exc

        self._reset()

    def _drop_failed_commit(self, exc: Exception) -> None:
        """Log ``exc``, then roll back and close the sessions of the failed commit.

        Takes this UnitOfWork off the context stack, as a commit does.
        """
        # ``commit()`` refused every DAO write beside the appended events, so
        # the sessions hold only outbox rows. Reconciliation rebuilds the rows
        # of the events, and ``_resave_queued_commands`` saves those of the
        # commands.
        logger.error("uow.commit_failed", exc_info=exc)
        if _uow_stack.top is self:
            _uow_stack.pop()
        # The events are stored, so a failed cleanup must not fail the commit.
        # The work after the commit opens new sessions, so close these first.
        for provider_name, session in self._sessions.items():
            try:
                self.domain.databases[provider_name]._rollback(session)
            except Exception:
                logger.exception("uow.rollback_failed")
            try:
                _close_session(session)
            except Exception:
                logger.exception("uow.session_close_failed")
        self._sessions = {}
        self._resave_queued_commands()

    def _resave_queued_commands(self) -> None:
        """Save again the queued commands' outbox rows that no database committed.

        Each provider's rows get a transaction of their own. When one fails, logs
        its command ids and adds them to ``_lost_command_ids``.
        """
        # Reconciliation cannot rebuild these rows: a stored command with no row
        # may also come from a transaction that rolled back.
        unsaved: defaultdict[str, list[Command]] = defaultdict(list)
        for command in self._queued_commands:
            provider_name = self._queued_command_providers[command._metadata.headers.id]
            if provider_name not in self._committed_providers:
                unsaved[provider_name].append(command)

        for provider_name, commands in unsaved.items():
            command_ids = [command._metadata.headers.id for command in commands]
            try:
                with UnitOfWork() as uow:
                    uow._queued_commands.extend(commands)
                    uow._queued_command_providers.update(
                        dict.fromkeys(command_ids, provider_name)
                    )
            except Exception:
                self._lost_command_ids.update(command_ids)
                logger.exception(
                    "uow.queued_commands_lost", extra={"command_ids": command_ids}
                )

    def _run_post_commit_work(
        self, span: Any, all_events: defaultdict[str, list[Any]]
    ) -> None:
        """Run the work that follows a durable commit.

        The after-commit callbacks run first, then the broker publishing, the
        after-publish callbacks, the event dispatch under sync event
        processing, and the deferred commands.

        A publish failure skips the after-publish callbacks and the event
        dispatch.

        Raises:
            TransactionError: If an event handler or a deferred command failed.
            Exception: A publish failure, unchanged, when no deferred command
                failed.
        """
        self._run_after_commit()
        try:
            self._publish_messages()
        except Exception as exc:
            # The deferred commands are already stored as handled by Protean,
            # so the engine will never handle them. Run them before this
            # failure is reported, or nothing ever will.
            deferred_failures = self._run_deferred_commands()
            if deferred_failures:
                self._raise_post_commit_failures(
                    span, all_events, [exc, *deferred_failures]
                )
            raise

        self._run_after_publish()
        self._run_post_commit_handlers(span, all_events)

    def _publish_messages(self) -> None:
        for stream, message, broker_name in self._messages_to_dispatch:
            if broker_name and broker_name in self.domain.brokers:
                self.domain.brokers[broker_name].publish(stream, message)
            else:
                self.domain.brokers["default"].publish(stream, message)

    def _run_post_commit_handlers(
        self, span: Any, all_events: defaultdict[str, list[Any]]
    ) -> None:
        """Dispatch events under sync event processing, then run the deferred commands.

        Raises:
            TransactionError: When an event handler or a deferred command
                fails. Its cause is the failure, or an ``ExceptionGroup`` of
                several. The rest still run.
        """
        failures: list[Exception] = []

        # Events are dispatched breadth-first from a queue, never re-entrantly.
        # Each handler's UnitOfWork, including a process manager's transition,
        # then commits fully before the next handler runs. A handler that
        # raises more events commits a nested UnitOfWork, which adds them to
        # the same chain-scoped queue. Only the outermost dispatch loop runs
        # them (ADR-0053).
        if current_domain.config["event_processing"] == Processing.SYNC.value:
            try:
                dispatch_events_sync(
                    (event for events in all_events.values() for event in events),
                    current_domain.handlers_for,
                )
            except Exception as exc:  # noqa: BLE001 - collected and raised below
                failures.append(exc)

        failures.extend(self._run_deferred_commands())
        self._raise_post_commit_failures(span, all_events, failures)

    def _run_deferred_commands(self) -> list[Exception]:
        """Run every deferred command once, in order, and return the failures."""
        # Take the list first, so a second ``commit()`` after a failed one does
        # not run a command again.
        commands, self._deferred_commands = self._deferred_commands, []

        # Each command runs even when an earlier one failed: they are
        # independent requests, and each was already stored as handled by
        # Protean. A BaseException (KeyboardInterrupt, SystemExit) stops the
        # process, which leaves the rest unhandled like any stop after commit.
        failures: list[Exception] = []
        for run_command in commands:
            try:
                run_command()
            except Exception as exc:  # noqa: BLE001 - collected and returned
                failures.append(exc)
        return failures

    def _raise_post_commit_failures(
        self,
        span: Any,
        all_events: defaultdict[str, list[Any]],
        failures: list[Exception],
    ) -> None:
        """Raise ``TransactionError`` when ``failures`` is not empty.

        Its cause is the one failure, or an ``ExceptionGroup`` of several.
        """
        # The commit has stored its writes by now, or only its events when the
        # database commit failed after the append. A failure is therefore
        # reported as a TransactionError, whatever its type. An ExpectedVersionError
        # passed through unchanged would make the enclosing handler's version
        # retry run it again: the command would save its write a second time,
        # and a call to an outside system before a deferred command would be
        # repeated.
        if not failures:
            return

        failure: Exception = (
            failures[0]
            if len(failures) == 1
            else ExceptionGroup(f"{len(failures)} failures after the commit", failures)
        )
        logger.error("uow.commit_failed", exc_info=failure)
        set_span_error(span, failure)
        raise self._transaction_error(failure, all_events) from failure

    def _transaction_error(
        self, exc: Exception, all_events: defaultdict[str, list[Any]]
    ) -> TransactionError:
        """Wrap a failed commit's exception in a ``TransactionError``."""
        # `str()` of a group is its own message and a count, so flatten that
        # one. For anything else `str()` is the message, and prefixing the type
        # would duplicate `original_exception`.
        if isinstance(exc, BaseExceptionGroup):
            original_message = describe_exception(exc)
        else:
            # A handler's exception reaches here too, and a user ``__str__``
            # that raises would otherwise replace the failure being reported.
            try:
                original_message = str(exc)
            except Exception:  # noqa: BLE001 - a __str__ is user code
                original_message = "<unprintable>"
        return TransactionError(
            f"Unit of Work commit failed: {describe_exception(exc)}",
            extra_info={
                "original_exception": exc.__class__.__name__,
                "original_message": original_message,
                "sessions": list(self._sessions.keys()),
                "events_count": sum(len(events) for events in all_events.values()),
                "messages_count": len(self._messages_to_dispatch),
            },
        )

    def _close_sessions(self) -> None:
        # ``remove()`` closes a scoped session and drops it from the registry.
        # The close returns its connection to the pool. The drop keeps a later
        # call from reusing the session.
        for session in self._sessions.values():
            _close_session(session)

        self._sessions = {}

    def _reset(self) -> None:
        self._close_sessions()
        self._messages_to_dispatch = []
        self._identity_map = defaultdict(dict)
        self._saved = set()
        self._written_aggregates = defaultdict(list)
        self._written = defaultdict(set)
        self._after_commit = []
        self._after_publish = []
        self._before_commit = []
        self._deferred_commands = []
        self._queued_commands = []
        self._queued_command_providers = {}
        self._committed_providers = set()
        self._lost_command_ids = set()
        self._pending_idempotency_results = {}
        self._state_undo = _StateUndo()
        self._in_progress = False

    def _reject_other_domain(self, action: str) -> None:
        """Raise ``TransactionError`` when another domain's context is active.

        Runs before any step of a commit or rollback, so the UnitOfWork stays
        in progress and on the stack. A nested UnitOfWork, a UnitOfWork started
        with no domain context, and a call with no domain context pass.
        """
        if self._nested or self._started_in is None:
            return
        active = _quiet_find_domain()
        # Domains can share a name, so they are compared by identity.
        if active is None or active is self._started_in:
            return
        raise TransactionError(
            f"UnitOfWork started in domain '{self._started_in.name}' cannot "
            f"{action} while domain '{active.name}' is active. A UnitOfWork "
            "commits and rolls back under the domain context it started in."
        )

    def _reject_work_of(self, domain: "Domain | None") -> None:
        """Raise ``TransactionError`` when this UnitOfWork started in a domain other than ``domain``.

        Passes when ``domain`` is None, and when this UnitOfWork started with no
        domain context.
        """
        _reject_mixed_domains(domain, self._started_in)

    def rollback(self) -> None:
        """Roll back all changes and close sessions.

        Raises:
            InvalidOperationError: If the UnitOfWork is not in progress.
            TransactionError: If another domain's context is active. Nothing is
                rolled back, and the UnitOfWork stays in progress.
        """
        if not self._in_progress:
            raise InvalidOperationError("UnitOfWork is not in progress")

        self._reject_other_domain("roll back")

        if self._nested:
            # With no savepoints, a nested UnitOfWork cannot roll back only its
            # own work. It marks the outermost UnitOfWork rollback-only instead.
            # The outermost UnitOfWork rolls the sessions back when it exits.
            # Its commit sees the flag, or an exception leaving its block calls
            # its rollback.
            outermost = _uow_stack.top
            if outermost is not None:
                outermost._rollback_only = True
            self._reset()
            return

        # Record UoW outcome for the access log wide event
        from protean.domain.context import has_domain_context  # noqa: PLC0415

        if has_domain_context():
            g._access_log_uow_outcome = "rolled_back"

        # ``_commit_sessions`` pops this UnitOfWork before the relational
        # commit. If that commit fails, the identity check keeps this second
        # pop from removing a parent UnitOfWork.
        if _uow_stack.top is self:
            _uow_stack.pop()

        # The transaction ends here, so drop the participant's exception and the
        # traceback it holds.
        self._rollback_cause = None

        self._advance_kept_versions()
        self._state_undo.restore(self._undoes_writes)

        try:
            for provider_name, session in self._sessions.items():
                self.domain.databases[provider_name]._rollback(session)

            logger.debug("uow.rollback_successful")
        except Exception:
            logger.exception("uow.rollback_failed")

        self._reset()

    def _get_session(
        self, provider_name: str, domain: "Domain | None" = None
    ) -> "SessionProtocol":
        provider = (domain or self.domain).databases[provider_name]
        return provider._get_session()

    def _initialize_session(
        self, provider_name: str, domain: "Domain | None" = None
    ) -> "SessionProtocol":
        new_session = self._get_session(provider_name, domain)
        self._sessions[provider_name] = new_session
        return new_session

    def get_session(
        self, provider_name: str, *, domain: "Domain | None" = None
    ) -> "SessionProtocol":
        """Return the session for ``provider_name``, opening one on first use.

        A new session comes from ``domain``'s provider, or from the active
        domain's when ``domain`` is None.

        Raises:
            TransactionError: If this UnitOfWork started in a domain other than
                that one. No session is opened. A UnitOfWork started with no
                domain context does not raise, and neither does a call with no
                ``domain`` and no active domain.
        """
        # ``current_domain`` is a proxy, and the check compares domains by identity.
        if domain is None or domain is current_domain:
            domain = _quiet_find_domain()
        self._reject_work_of(domain)
        if provider_name in self._sessions:
            return self._sessions[provider_name]
        else:
            return self._initialize_session(provider_name, domain)

    @staticmethod
    def _extract_partition_key(
        message: Any, partition_keys: dict[str, str], backfill_suffix: str
    ) -> str | None:
        """Return the validated partition key for ``message``, or ``None``.

        For a partitioned category, reads the key field off the message, converts
        it to a string and validates it (see ADR-0028).

        Args:
            message: The event or command being written to the outbox.
            partition_keys: The domain's ``stream_category -> field`` map.
            backfill_suffix: The configured reserved backfill suffix.

        Returns:
            The validated partition key, or ``None`` when the message's category
            is not in ``partition_keys``.

        Raises:
            ValidationError: If the key value is unsafe to route. The error
                fails the caller's transaction, so no outbox row is written
                for the message.
        """
        from protean.utils.outbox import invalid_partition_key_reason  # noqa: PLC0415

        domain_meta = message._metadata.domain if message._metadata else None
        category = domain_meta.stream_category if domain_meta else None
        if not category or category not in partition_keys:
            return None

        field = partition_keys[category]
        raw = getattr(message, field, None)
        partition_key = str(raw) if raw is not None else None

        reason = invalid_partition_key_reason(partition_key, backfill_suffix)
        if reason:
            raise ValidationError(
                {
                    "partition_key": [
                        f"Invalid `sequential_by` key on `{category}`: {reason}"
                    ]
                }
            )
        return partition_key

    def register_message(
        self, stream: str, message: dict[str, Any], broker_name: str | None = None
    ) -> None:
        """Queue ``message`` for publishing on ``stream`` after the commit.

        The message goes to the ``broker_name`` broker, or to ``default`` when
        ``broker_name`` is None or names no broker of the domain.
        """
        self._messages_to_dispatch.append((stream, message, broker_name))


def _reject_mixed_domains(domain: "Domain | None", started_in: "Domain | None") -> None:
    """Raise ``TransactionError`` when ``domain`` is not ``started_in``.

    Passes when either is None, as for a UnitOfWork started with no domain
    context.
    """
    # Domains can share a name, so they are compared by identity.
    if domain is None or started_in is None or domain is started_in:
        return
    raise TransactionError(
        f"Domain '{domain.name}' cannot work inside a UnitOfWork started in "
        f"domain '{started_in.name}'. Run each domain's work in its own domain "
        "context, outside the other domain's UnitOfWork."
    )


def _reject_add_of(domain: "Domain") -> None:
    """Raise ``TransactionError`` when ``add()`` on a repository of ``domain`` would run in another domain's UnitOfWork.

    With no UnitOfWork active, ``add()`` starts one in the active domain, so
    that domain is compared.
    """
    uow = _uow_stack.top
    if uow is not None:
        uow._reject_work_of(domain)
        return
    active = _quiet_find_domain()
    if active is None or active is domain:
        return
    raise TransactionError(
        f"A repository of domain '{domain.name}' cannot add while domain "
        f"'{active.name}' is active. Call add() in the repository's own domain "
        "context."
    )


def _record_events_raised(all_events: defaultdict[str, list[Any]]) -> None:
    """Add the names of the events raised to the access log wide event."""
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    if has_domain_context():
        event_names = [
            event.__class__.__name__
            for events in all_events.values()
            for event in events
        ]
        prev = getattr(g, "_access_log_events_raised", None) or []
        g._access_log_events_raised = prev + event_names


def _warn_multiple_aggregate_types(uow: UnitOfWork) -> None:
    """Log a warning when more than one aggregate class raised events in ``uow``."""
    # In DDD, a transaction changes one aggregate. Domain events carry
    # changes to other aggregates.
    aggregate_classes_with_events: set[type] = set()
    for _, item in uow._items_to_commit():
        if item._events:
            aggregate_classes_with_events.add(type(item))
    if len(aggregate_classes_with_events) > 1:
        class_names = sorted(cls.__name__ for cls in aggregate_classes_with_events)
        logger.warning(
            "Multiple aggregate types modified in a single UnitOfWork: %s. "
            "Consider limiting each transaction to one aggregate and using "
            "domain events for cross-aggregate coordination.",
            ", ".join(class_names),
        )


def _set_message_ids_on_span(span: Any) -> None:
    """Set the correlation and causation ids of the message in context on ``span``."""
    msg = g.get("message_in_context")
    if msg is None or not hasattr(msg, "metadata") or not msg.metadata:
        return
    domain_meta = getattr(msg.metadata, "domain", None)
    if domain_meta is None:
        return
    correlation_id = getattr(domain_meta, "correlation_id", None)
    if correlation_id:
        span.set_attribute("protean.correlation_id", correlation_id)

    causation_id = getattr(domain_meta, "causation_id", None)
    if causation_id:
        span.set_attribute("protean.causation_id", causation_id)


def _close_session(session: Any) -> None:
    # Only a scoped session, such as SQLAlchemy's, has ``remove()``. A plain
    # session has only ``close()``.
    remove = getattr(session, "remove", None)
    if remove is not None:
        remove()
    else:
        session.close()


def _describe_write(entity_cls: type) -> str:
    """Name a written entity class by its kind of element, for an error message."""
    kind = str(getattr(entity_cls, "element_type", "entity")).lower()
    return f"{kind.replace('_', ' ')} `{entity_cls.__name__}`"


class _OutboxSettings(NamedTuple):
    """The values every outbox row of one commit is built from."""

    priority: int
    internal_broker: str
    external_brokers: list[str]
    partition_keys: dict[str, str]
    backfill_suffix: str


def _build_outbox_rows(
    uow: UnitOfWork, all_events: defaultdict[str, list[Any]]
) -> list[tuple["OutboxRepository", "Outbox"]]:
    """Build the outbox rows of ``uow`` and run their pre-persist hooks.

    The rows are for its events and its queued commands. Returns no rows when the
    domain has no outbox. Opens a session for a provider that has rows but no
    session yet.
    """
    from protean.utils.outbox import (  # noqa: PLC0415
        DEFAULT_TARGET_BROKER,
        _outbox_provider_names,
        backfill_suffix_from_config,
    )

    # ``domain.process()`` or a ``processing_priority()`` block sets the
    # priority of the current context.
    priority = current_priority()

    if not uow.domain.has_outbox:
        return []

    outbox_config = uow.domain.config.get("outbox", {})
    # Always tag the internal row with the configured internal broker.
    # The composite (message_id, target_broker) unique index relies on
    # target_broker never being NULL: PostgreSQL and SQLite treat NULLs
    # as distinct in a UNIQUE index, so a NULL target_broker would
    # defeat message_id idempotency. Published events additionally get
    # one row per external broker.
    settings = _OutboxSettings(
        priority=priority,
        internal_broker=outbox_config.get("broker", DEFAULT_TARGET_BROKER),
        external_brokers=outbox_config.get("external_brokers", []),
        # Partition-per-key routing (ADR-0028): categories a sequential_by
        # handler declared, and the configured backfill suffix the key must
        # not collide with (read here, not hardcoded, so a custom suffix is
        # honored). Both are inert when no handler opts in.
        partition_keys=uow.domain._partition_keys,
        backfill_suffix=backfill_suffix_from_config(uow.domain.config),
    )

    # The providers come from the events and the commands, never from the open
    # sessions, because an event-sourced aggregate joins the identity map without
    # opening one. ``_gather_events`` adds a provider only when it has events.
    messages = {provider: list(events) for provider, events in all_events.items()}
    if uow._queued_commands:
        written = {*all_events, *uow._written}
        # Only these providers have a processor that publishes the row.
        written.intersection_update(_outbox_provider_names(uow.domain))
        for command in uow._queued_commands:
            provider_name = uow._queued_command_providers.setdefault(
                command._metadata.headers.id,
                _command_provider(command, written, settings),
            )
            messages.setdefault(provider_name, []).append(command)

    outbox_rows: list[tuple[OutboxRepository, Outbox]] = []
    for provider_name, provider_messages in messages.items():
        outbox_rows.extend(
            _provider_outbox_rows(uow, provider_name, provider_messages, settings)
        )
    return outbox_rows


def _command_provider(
    command: "Command", written: set[str], settings: _OutboxSettings
) -> str:
    """Return the provider whose outbox gets the row of ``command``.

    ``written`` holds the providers that the transaction writes to.
    """
    own: str = command.meta_.part_of.meta_.database
    # Each provider commits on its own. A row on a provider that the transaction
    # writes to anyway commits or rolls back with those writes. The rows of one
    # partition key need one table to keep their order, so a partitioned command
    # stays with its aggregate.
    domain_meta = command._metadata.domain
    category = domain_meta.stream_category if domain_meta else None
    if not written or own in written or category in settings.partition_keys:
        return own
    return min(written)


def _provider_outbox_rows(
    uow: UnitOfWork,
    provider_name: str,
    messages: list[Any],
    settings: _OutboxSettings,
) -> list[tuple["OutboxRepository", "Outbox"]]:
    """Build the outbox rows for one provider's events and commands, in order."""
    # An event-sourced aggregate makes no DAO call, so its provider may have
    # no session yet.
    if provider_name not in uow._sessions:
        uow._initialize_session(provider_name)

    outbox_repo = uow.domain._get_outbox_repo(provider_name)

    # ``sequence_number`` holds each message's position in this provider's part
    # of the commit. Rows with equal priority and equal ``created_at`` then
    # claim in that order. Each provider has its own outbox table, so the
    # count starts at 0 per provider. An event's rows for external brokers
    # share its number.
    rows: list[tuple[OutboxRepository, Outbox]] = []
    for sequence_number, message in enumerate(messages):
        for outbox_message in _outbox_rows_for_message(
            uow, message, sequence_number, settings
        ):
            outbox_repo._dao.apply_pre_persist_hooks(outbox_message)
            rows.append((outbox_repo, outbox_message))
    return rows


def _outbox_rows_for_message(
    uow: UnitOfWork, message: Any, sequence_number: int, settings: _OutboxSettings
) -> Iterator["Outbox"]:
    """Yield the internal outbox row for an event or command, then one per external broker.

    Only a published event gets external rows. A command's row takes the priority
    of the command, and an event's row takes the priority of the commit. Every
    row carries the same message, trace and partition fields. Each row has its
    own ``id`` and ``created_at``, and its own ``target_broker``.
    """
    from protean.utils.outbox import Outbox  # noqa: PLC0415

    correlation_id = None
    causation_id = None
    stream_category = None
    priority = settings.priority
    if message._metadata and message._metadata.domain:
        correlation_id = message._metadata.domain.correlation_id
        causation_id = message._metadata.domain.causation_id
        stream_category = message._metadata.domain.stream_category
        if message._metadata.domain.kind == "COMMAND":
            priority = message._metadata.domain.priority

    # The engine routes messages by partition key for per-key sequential
    # processing. The key is validated here, in the caller's transaction, so a
    # bad value fails the caller's operation and never enters the outbox
    # (ADR-0028). A category without partitioning leaves it None.
    partition_key = uow._extract_partition_key(
        message, settings.partition_keys, settings.backfill_suffix
    )

    # A published event also gets a row for each external broker. A separate
    # OutboxProcessor processes each of those rows.
    target_brokers = [settings.internal_broker]
    if settings.external_brokers and getattr(
        message.__class__.meta_, "published", False
    ):
        target_brokers.extend(settings.external_brokers)

    for target_broker in target_brokers:
        yield Outbox.create_message(
            message_id=message._metadata.headers.id,
            stream_name=message._metadata.headers.stream,
            message_type=message._metadata.headers.type,
            data=message.payload,
            metadata=message._metadata,
            priority=priority,
            correlation_id=correlation_id,
            causation_id=causation_id,
            sequence_number=sequence_number,
            target_broker=target_broker,
            partition_key=partition_key,
            stream_category=stream_category,
        )


def _flush_sessions(uow: UnitOfWork) -> None:
    """Flush every session of ``uow`` through its provider, in provider-name order."""
    # The in-memory session's flush checks the recorded versions and holds
    # the provider lock until commit, as the SQL row locks do, so no other
    # commit lands in between. A provider whose writes are final when the
    # DAO saves (Elasticsearch) checks versions on that save and does
    # nothing on flush. Flushing in provider-name order, not enlistment
    # order, takes the held provider locks in one order in every Unit of
    # Work, so two that enlist the same providers in opposite orders cannot
    # deadlock.
    for provider_name, session in sorted(uow._sessions.items()):
        uow.domain.databases[provider_name]._flush(session)


def _append_events(all_events: defaultdict[str, list[Any]]) -> None:
    """Append every event to the active domain's event store, in order."""
    event_store = current_domain.event_store
    for events in all_events.values():
        for event in events:
            event_store.append(event)


def _save_outbox_rows(outbox_rows: list[tuple["OutboxRepository", "Outbox"]]) -> None:
    """Save each outbox row unless a row with its key already exists."""
    # Save the outbox rows while this UnitOfWork is still the active
    # context, so they enlist in its sessions and commit with them. Their
    # hooks already ran when they were built. A reconcile sweep that
    # runs after the append can write a row first. That row is kept,
    # and this commit skips its own copy instead of failing. The rows of
    # one outbox go in one savepoint. When the database rejects one, or one
    # fails a unique-field check, the rows are saved one at a time, so only
    # a row whose key another row holds is skipped.
    rows_by_repo: dict[OutboxRepository, list[Outbox]] = {}
    for outbox_repo, outbox_row in outbox_rows:
        rows_by_repo.setdefault(outbox_repo, []).append(outbox_row)
    for outbox_repo, rows in rows_by_repo.items():
        outbox_repo._dao._save_all_if_absent(rows)


def _commit_sessions(uow: UnitOfWork) -> None:
    """Take ``uow`` off the context stack, then commit its sessions.

    Advances the versions of each provider's aggregates once that provider's
    writes are durable.
    """
    # Exit the UnitOfWork context: the relational commit below (and any
    # further operations) are no longer part of this transaction. Guard
    # on identity so that if the commit below fails and __exit__ then
    # calls rollback() (which also pops), the two pops together cannot
    # pop a *parent* UnitOfWork off the stack in a nested scenario.
    if _uow_stack.top is uow:
        _uow_stack.pop()

    # A provider that opened no session (Elasticsearch, for one) has
    # already kept its writes, so its aggregates advance now.
    for provider_name in uow._identity_map.keys() - uow._sessions.keys():
        uow._advance_next_versions(provider_name)

    # Versions advance as each provider commits. When a later provider fails,
    # the rollback does not rewind the aggregates whose write is already
    # durable.
    #
    # ``default`` commits first. A sql event store that shares ``default``
    # enlists it last, at the pre-commit append. Its events must still be
    # durable before the rows of other providers, as they are with an event
    # store that writes outside the transaction. Reconciliation rebuilds
    # outbox rows from events, and never events from rows.
    ordered = sorted(uow._sessions.items(), key=lambda item: item[0] != "default")
    for provider_name, session in ordered:
        uow.domain.databases[provider_name]._commit(session)
        uow._committed_providers.add(provider_name)
        # ``dropped_rows`` is an optional part of the session contract.
        uow._dropped_rows.update(getattr(session, "dropped_rows", ()))
        uow._advance_next_versions(provider_name)
        uow._state_undo.drop(provider_name)


def _record_commit_success(uow: UnitOfWork, total_events: int) -> None:
    """Record the commit metrics and the access log outcome of a committed ``uow``."""
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    metrics = get_domain_metrics(uow.domain)
    metrics.uow_commits.add(1)
    metrics.uow_events_per_commit.record(total_events)

    # Record UoW outcome for the access log wide event
    if has_domain_context():
        g._access_log_uow_outcome = "committed"

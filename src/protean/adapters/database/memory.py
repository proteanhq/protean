"""The memory database, which keeps records in Python dicts."""

import contextlib
import copy
import json
import typing
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from threading import RLock
from typing import TYPE_CHECKING, cast, override
from uuid import UUID

from protean.core.database_model import BaseDatabaseModel, string_renames
from protean.core.index import Index
from protean.core.queryset import ResultSet
from protean.exceptions import (
    DatabaseError,
    ExpectedVersionError,
    IncorrectUsageError,
    NotSupportedError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.infra.dao_write import _unique_key_indexes
from protean.infra.registry import databases
from protean.port.dao import (
    BoundedDeletePort,
    DAOPort,
    InsertIfAbsentPort,
    LookupPort,
    RawQueryDAOPort,
)
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SessionProtocol,
)
from protean.utils import (
    DomainObjects,
    _fully_qualified_name,
    ensure_utc_aware,
    occ_trace,
)
from protean.utils.class_form import FRAMEWORK_BUILT
from protean.utils.container import Options
from protean.utils.globals import current_uow
from protean.utils.query import F, Q, RegisterLookupMixin, split_lookup_key
from protean.utils.reflection import fields, id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain


class _ReverseCompare:
    """A value wrapper that inverts every comparison, for a descending sort."""

    def __init__(self, value: typing.Any) -> None:
        self.value = value

    def __lt__(self, other: typing.Any) -> bool:
        if isinstance(other, _ReverseCompare):
            return bool(self.value > other.value)
        return bool(self.value > other)

    def __le__(self, other: typing.Any) -> bool:
        if isinstance(other, _ReverseCompare):
            return bool(self.value >= other.value)
        return bool(self.value >= other)

    @override
    def __eq__(self, other: object) -> bool:
        if isinstance(other, _ReverseCompare):
            return bool(self.value == other.value)
        return bool(self.value == other)

    @override
    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __gt__(self, other: typing.Any) -> bool:
        if isinstance(other, _ReverseCompare):
            return bool(self.value < other.value)
        return bool(self.value < other)

    def __ge__(self, other: typing.Any) -> bool:
        if isinstance(other, _ReverseCompare):
            return bool(self.value <= other.value)
        return bool(self.value <= other)

    @override
    def __repr__(self) -> str:
        return f"_ReverseCompare({self.value!r})"


class MemoryModel(BaseDatabaseModel, DatabaseModelPort):
    """The database model for records in the in-memory store."""

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    @classmethod
    @override
    def _get_value(cls, item: dict[str, typing.Any], key: str) -> typing.Any:
        return item[key]

    @classmethod
    @override
    def from_entity(cls, entity: typing.Any) -> dict[str, typing.Any]:
        return cls._entity_to_dict(entity)

    @classmethod
    @override
    def _declared_renames(cls, model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
        """Read ``name = "full_name"`` as a rename of ``name``.

        The memory store keeps each record under its attribute names.
        """
        return string_renames(model_cls)


def _model_metaclass(database_model_cls: type[typing.Any]) -> type[typing.Any]:
    """Return a metaclass for the bases ``MemoryModel`` and ``database_model_cls``."""
    memory_meta, user_meta = type(MemoryModel), type(database_model_cls)
    if issubclass(memory_meta, user_meta):
        return memory_meta
    if issubclass(user_meta, memory_meta):
        return user_meta
    # Python refuses a class whose bases have unrelated metaclasses, so a
    # user model with its own metaclass needs one derived from both.
    return type(user_meta.__name__, (user_meta, memory_meta), {})


def _refuse_stale_versions(
    live: dict[str, typing.Any], checks: dict[tuple[str, typing.Any], int]
) -> None:
    """Refuse a commit when a checked record's live ``_version`` has moved.

    Raises:
        ExpectedVersionError: A record in ``checks`` no longer holds its
            expected version in ``live``.
    """
    for (schema, identifier), expected in checks.items():
        stored = live.get(schema, {}).get(identifier)
        stored_version = stored.get("_version") if stored is not None else None
        if stored_version != expected:
            if occ_trace.is_active():
                # Raw conflict observation, taken under the provider lock
                # (the same lock the compare-and-set holds): the version
                # this writer read as its base, and the live version that
                # no longer matches it.
                occ_trace.record(
                    stream=f"{schema}:{identifier}",
                    base=expected,
                    outcome="conflicted",
                    version_after=stored_version,
                )
            raise ExpectedVersionError(
                f"Wrong expected version: {expected} "
                f"(Schema: {schema}, Identifier: {identifier}, "
                f"Version: {stored_version})"
            )


def _refuse_changed_rows(
    live: dict[str, typing.Any],
    checks: dict[tuple[str, typing.Any], dict[str, typing.Any]],
) -> None:
    """Refuse a commit when a checked row in ``live`` changed or is gone.

    Raises:
        ExpectedVersionError: The stored row in ``live`` no longer equals the
            row ``checks`` recorded for it, or is gone.
    """
    for (schema, identifier), recorded in checks.items():
        stored = live.get(schema, {}).get(identifier)
        if stored != recorded:
            raise ExpectedVersionError(
                f"Row changed by another session "
                f"(Schema: {schema}, Identifier: {identifier})"
            )


def _record_committed_versions(
    live: dict[str, typing.Any], checks: dict[tuple[str, typing.Any], int]
) -> None:
    """Record a ``committed`` entry for each checked record still in ``live``.

    Does nothing unless OCC tracing is active.
    """
    if occ_trace.is_active():
        # Every checked record merged cleanly. The version is read back from
        # the live store after the merge, raw and still under the lock.
        for (schema, identifier), expected in checks.items():
            merged = live.get(schema, {}).get(identifier)
            if merged is None:
                # The record was version-checked and then deleted in this
                # same session, so there is no resulting version to record.
                # A delete is not the version-advancing compare-and-set the
                # OCC spec models, so it is left out of the trace.
                continue
            occ_trace.record(
                stream=f"{schema}:{identifier}",
                base=expected,
                outcome="committed",
                version_after=merged.get("_version"),
            )


class MemorySession:
    """A session over a private deep copy of the provider's in-memory store.

    A new session copies the whole store. Inside a unit of work that already
    holds a session for this provider, it reuses that session's copy unless
    ``new_connection`` is true. Reads and writes go to the copy, so another
    session never sees this one's uncommitted changes.

    Change records only through :meth:`write` and :meth:`delete`, which update
    the copy and record the change for :meth:`commit`.

    :meth:`commit` checks each recorded version, and each row ``update_all``
    wrote, against the live store. It then merges only the changed records
    into it. A stale write raises
    :class:`~protean.exceptions.ExpectedVersionError`. Sessions that change
    different records do not overwrite each other.
    """

    # Keys of the session store:
    #
    # - ``data``: the deep-copied databases this session reads and writes.
    # - ``lock``: a reentrant lock shared per provider.
    # - ``counters``: per auto-increment field, the highest number assigned or
    #   stored so far.
    # - ``ops``: the pending changeset, ``(schema, identifier)`` -> "write" or
    #   "delete". The last op per record wins.
    # - ``version_checks``: ``(schema, identifier)`` -> the ``_version`` the
    #   live store must still hold for the commit to apply.
    # - ``row_checks``: ``(schema, identifier)`` -> the row the live store
    #   must still hold for the commit to apply. ``DictDAO.update_all`` records
    #   it from ``originals``.
    # - ``originals``: ``(schema, identifier)`` -> the row the session copy
    #   held before this session's first write to it. A record whose first
    #   change is a delete or an insert has none.
    # - ``created``: the ``(schema, identifier)`` of each record this session
    #   inserted.
    # - ``if_absent``: ``(schema, identifier)`` -> a check of whether a live
    #   record holds the row's unique key, the row's entity class, and a
    #   function that gives an entity's stored identifier. ``DictDAO``'s
    #   ``*_if_absent`` members write these rows. When another session
    #   committed a record with the row's key first, :meth:`flush` refuses the
    #   row if its aggregate holds events, and otherwise the commit drops it.
    # - ``dropped``: the ``(schema, identifier)`` of each row the latest commit
    #   dropped that way. Each commit resets it.
    # - ``flush_held``: ``True`` while a passed :meth:`flush` holds ``lock`` for
    #   this thread until commit, rollback or close.
    _db: dict[str, typing.Any]

    def __init__(
        self, provider: "MemoryDatabase", new_connection: bool = False
    ) -> None:
        self._provider = provider
        self.is_active = True

        if (
            current_uow and self._provider.name in current_uow._sessions
        ) and not new_connection:
            self._db = cast(
                MemorySession, current_uow._sessions[self._provider.name]
            )._db
        else:
            lock = self._provider._locks.setdefault(self._provider.name, RLock())
            # ``commit`` merges into the live store in place. An unlocked
            # deepcopy could iterate a dict while another thread's commit
            # resizes it. The copy would then raise "dictionary changed size
            # during iteration". The lock is reentrant. A caller that already
            # holds it on this thread can call here, such as a claim under
            # ``claim_lock``.
            with lock:
                data = copy.deepcopy(self._provider._databases)
            self._db = {
                "data": data,
                "lock": lock,
                "counters": self._provider._counters,
                "ops": {},
                "version_checks": {},
                "row_checks": {},
                "originals": {},
                "created": set(),
                "if_absent": {},
                "dropped": set(),
                "flush_held": False,
            }

    def write(
        self,
        schema: str,
        identifier: typing.Any,
        record: typing.Any,
        is_new: bool = False,
    ) -> None:
        """Store ``record`` in the session copy and mark it for the commit merge.

        ``is_new=True`` marks a record this session inserted.
        :meth:`record_version_check` then skips the record, because the live
        store holds no earlier version of it.
        """
        self._keep_original(schema, identifier)
        self._db["data"][schema][identifier] = record
        self._db["ops"][(schema, identifier)] = "write"
        if is_new:
            self._db["created"].add((schema, identifier))

    def delete(self, schema: str, identifier: typing.Any) -> None:
        """Drop ``identifier`` from the session copy and mark it for the merge."""
        self._db["data"][schema].pop(identifier, None)
        self._db["ops"][(schema, identifier)] = "delete"

    def _keep_original(self, schema: str, identifier: typing.Any) -> None:
        """Keep the row the session copy holds before this session's first change to it."""
        key = (schema, identifier)
        if key in self._db["ops"]:
            return
        # A write replaces the row's dict and never changes it in place, so the
        # kept dict needs no copy.
        held = self._db["data"][schema].get(identifier)
        if held is not None:
            self._db["originals"][key] = held

    def record_version_check(
        self, schema: str, identifier: typing.Any, expected_version: int
    ) -> None:
        """Record the version the live store must still hold for the commit to apply.

        The first version recorded for a record wins. One session can update an
        aggregate twice. The commit then compares the live store with the
        aggregate's version at the start of the session.

        The method skips a record this session inserted. The live store holds
        no earlier version of it.
        """
        if (schema, identifier) in self._db["created"]:
            return
        self._db["version_checks"].setdefault((schema, identifier), expected_version)

    def record_row_check(self, schema: str, identifier: typing.Any) -> None:
        """Make the commit apply only while the live store holds the original row.

        The original row is the row the session copy held before this
        session first wrote the record. The method skips a record with no
        original row, such as a record this session inserted.
        """
        key = (schema, identifier)
        if key not in self._db["originals"]:
            return
        self._db["row_checks"][key] = self._db["originals"][key]

    def write_if_absent(
        self,
        schema: str,
        identifier: typing.Any,
        key_taken: typing.Callable[
            [dict[str, typing.Any], dict[typing.Any, typing.Any]], bool
        ],
        entity_cls: "type[BaseEntity]",
        stored_identifier: typing.Callable[[typing.Any], typing.Any],
    ) -> None:
        """Make the commit drop the written record when ``key_taken`` returns true.

        ``key_taken`` receives two arguments. The first is the record as this
        session last wrote it. The second is the live records of ``schema``
        that this session neither wrote nor deleted. It returns whether a live record holds the record's unique key.

        :meth:`flush` raises instead when the Unit of Work saved an
        ``entity_cls`` aggregate that holds events and whose
        ``stored_identifier`` is ``identifier``.
        """
        self._db["if_absent"][(schema, identifier)] = (
            key_taken,
            entity_cls,
            stored_identifier,
        )

    @property
    def dropped_rows(self) -> frozenset[tuple[str, typing.Any]]:
        """The ``(schema, identifier)`` of each row the latest :meth:`commit` dropped.

        The commit drops a row when a live record holds its unique key.
        """
        return frozenset(self._db["dropped"])

    def _clear_changeset(self) -> None:
        self._db["ops"].clear()
        self._db["version_checks"].clear()
        self._db["row_checks"].clear()
        self._db["originals"].clear()
        self._db["created"].clear()
        self._db["if_absent"].clear()

    def _rows_whose_key_is_taken(
        self, live: dict[str, typing.Any]
    ) -> list[tuple[str, typing.Any]]:
        """Return each ``*_if_absent`` row whose unique key a live record now holds.

        Another session committed that record after this session checked the key.
        """
        ops = self._db["ops"]
        taken: list[tuple[str, typing.Any]] = []
        # A row this method returns keeps its live record, whose key can then
        # take the key of another row. Repeat until no new row is taken.
        while True:
            newly_taken = [
                row
                for row in self._db["if_absent"]
                if ops.get(row) == "write"
                and row not in taken
                and self._key_is_taken(row, live, taken)
            ]
            if not newly_taken:
                return taken
            taken.extend(newly_taken)

    def _key_is_taken(
        self,
        row: tuple[str, typing.Any],
        live: dict[str, typing.Any],
        taken: list[tuple[str, typing.Any]],
    ) -> bool:
        """Whether a live record holds the unique key of ``row``.

        The check skips each live record this session writes or deletes,
        except a record of ``taken``, which the commit leaves as it is.
        """
        schema, identifier = row
        key_taken: typing.Callable[
            [dict[str, typing.Any], dict[typing.Any, typing.Any]], bool
        ] = self._db["if_absent"][row][0]
        ops = self._db["ops"]
        others = {
            record_id: record
            for record_id, record in live.get(schema, {}).items()
            if (schema, record_id) not in ops or (schema, record_id) in taken
        }
        return key_taken(self._db["data"][schema][identifier], others)

    def _refuse_rows_with_events(self, rows: list[tuple[str, typing.Any]]) -> None:
        """Refuse the commit when an aggregate of ``rows`` holds events.

        Dropping such a row would leave its events in the event store with no
        row behind them.

        Raises:
            ExpectedVersionError: An aggregate of ``rows`` holds events.
        """
        for schema, identifier in rows:
            _, entity_cls, stored_identifier = self._db["if_absent"][
                (schema, identifier)
            ]
            if self._holds_events(entity_cls, stored_identifier, identifier):
                raise ExpectedVersionError(
                    f"Unique key already taken "
                    f"(Schema: {schema}, Identifier: {identifier})"
                )

    @staticmethod
    def _holds_events(
        entity_cls: "type[BaseEntity]",
        stored_identifier: typing.Callable[[typing.Any], typing.Any],
        identifier: typing.Any,
    ) -> bool:
        """Return True when the Unit of Work saved a matching aggregate with events.

        A matching aggregate is an ``entity_cls`` whose ``stored_identifier`` is
        ``identifier``.
        """
        # Read at flush time, so an event raised after the save counts, as it
        # does for the Unit of Work's own event gathering. The match goes
        # through the stored identifier, because a database model can store the
        # identifier in another form than the aggregate holds it.
        if not current_uow or entity_cls.element_type != DomainObjects.AGGREGATE:
            return False
        return any(
            type(item) is entity_cls
            and item._events
            and stored_identifier(item) == identifier
            for _, item in current_uow._items_to_commit()
        )

    def _drop_rows(self, rows: list[tuple[str, typing.Any]]) -> None:
        for schema, identifier in rows:
            del self._db["ops"][(schema, identifier)]
            self._db["data"][schema].pop(identifier, None)
            self._db["dropped"].add((schema, identifier))

    def flush(self) -> None:
        """Check recorded versions, rows and unique keys, and hold the provider lock.

        The lock stays held until :meth:`commit`, :meth:`rollback` or
        :meth:`close`. Changes nothing in the store. A Unit of Work calls it
        before it appends events. A stale write then fails before any event is
        durable. No other session can commit between this check and
        :meth:`commit`. ``DAO.flush`` and the flush for an
        ``Auto(increment=True)`` key call :meth:`_flush_without_hold`, which
        takes no hold.

        A ``*_if_absent`` row whose unique key another session committed first
        stays staged when its aggregate holds no events, and the commit drops
        it.

        Raises:
            ExpectedVersionError: A recorded version is stale, another
                session changed or deleted a row ``update_all`` wrote, or
                another session committed the unique key of a ``*_if_absent``
                row whose aggregate holds events. The lock is released before the error
                propagates.
        """
        lock = self._db["lock"]
        lock.acquire()
        try:
            self._check_against_live_store()
        except BaseException:
            lock.release()
            # A failed flush after a passed one also drops the earlier hold.
            self._release_flush_hold()
            raise
        if self._db["flush_held"]:
            # A second flush keeps the single hold the first one took.
            lock.release()
        self._db["flush_held"] = True

    def _flush_without_hold(self) -> None:
        """Run :meth:`flush`'s checks under the provider lock and release it on return.

        A hold an earlier :meth:`flush` took stays held, pass or fail.

        Raises:
            ExpectedVersionError: As :meth:`flush` raises it.
        """
        with self._db["lock"]:
            self._check_against_live_store()

    def _check_against_live_store(self) -> None:
        """Refuse a stale version, a changed row, or a taken key whose aggregate holds events.

        The caller holds the provider lock.
        """
        live = self._provider._databases
        _refuse_stale_versions(live, self._db["version_checks"])
        _refuse_changed_rows(live, self._db["row_checks"])
        # A flush only refuses. A drop here would let an event raised
        # after this flush, before the Unit of Work's own flush, reach the
        # event store with no row.
        self._refuse_rows_with_events(self._rows_whose_key_is_taken(live))

    def _release_flush_hold(self) -> None:
        if self._db["flush_held"]:
            self._db["flush_held"] = False
            self._db["lock"].release()

    def commit(self) -> None:
        """Validate optimistic-concurrency versions and merge changes to the store.

        Runs the version and row checks and the merge together under the
        provider lock, so the whole compare-and-set is atomic with respect to
        other sessions' commits. A version mismatch, or a row ``update_all``
        wrote that another session changed or deleted, raises
        :class:`ExpectedVersionError` and leaves the live store untouched.
        Either way, the commit releases the lock a passed :meth:`flush` holds.
        """
        try:
            self._merge_into_live_store()
        finally:
            self._release_flush_hold()

    def _merge_into_live_store(self) -> None:
        with self._db["lock"]:
            live = self._provider._databases
            data = self._db["data"]
            checks = self._db["version_checks"]
            self._db["dropped"].clear()

            _refuse_stale_versions(live, checks)
            _refuse_changed_rows(live, self._db["row_checks"])

            # A write on this thread can commit a row's key after the flush.
            # The events are already appended here, so the commit drops the
            # row whether or not its aggregate holds any.
            self._drop_rows(self._rows_whose_key_is_taken(live))

            # The merge goes record by record, so concurrent writes to other
            # records survive.
            for (schema, identifier), op in self._db["ops"].items():
                if op == "write":
                    live[schema][identifier] = data[schema][identifier]
                elif schema in live:  # op == "delete"
                    live[schema].pop(identifier, None)

            _record_committed_versions(live, checks)

            # Clear the changeset so a repeated commit is a no-op.
            self._clear_changeset()

    def rollback(self) -> None:
        """Discard the pending changeset.

        The lock a passed :meth:`flush` holds is released.
        """
        # Only ``commit`` writes the changes to the live store.
        self._clear_changeset()
        self._release_flush_hold()

    def close(self) -> None:
        """Release the provider lock if a passed :meth:`flush` still holds it."""
        self._release_flush_hold()


class MemoryDatabase(RegisterLookupMixin, RawQueryDatabasePort):
    """Database adapter that keeps data in memory, in Python dicts."""

    database_type = "memory"
    database_model_class = MemoryModel

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """Include ``OPTIMISTIC_LOCKING``, which holds for concurrent writers too.

        The version-guarded write path is ``repository.add`` and the DAO's
        ``update()``, both through ``save()``. On that path,
        :meth:`MemorySession.commit` checks the aggregate version against the
        live store under the provider lock. Of two overlapping writers of one
        aggregate, the stale one raises
        :class:`~protean.exceptions.ExpectedVersionError`. The aggregate root is
        the concurrency boundary, so a change to a child entity is guarded only
        through the root's version. See ``docs/reference/guarantees.md``.
        """
        return (
            DatabaseCapabilities.IN_MEMORY
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, typing.Any]
    ) -> None:
        self.name = name
        self.domain = domain
        self.config = config

        self._databases: dict[str, dict[typing.Any, typing.Any]] = defaultdict(dict)
        # A claim holds the lock and then commits its own session. That commit
        # takes the lock again on the same thread. A reentrant lock lets the
        # second acquire succeed with no deadlock.
        self._locks: dict[str, RLock] = defaultdict(RLock)
        self._counters: dict[str, int] = defaultdict(int)

        # Caches each built or decorated model class by the entity's qualified name.
        self._database_model_classes: dict[str, type[typing.Any]] = {}

    @override
    def get_session(self) -> MemorySession:
        return MemorySession(self)

    @override
    def get_connection(self, session_cls: typing.Any = None) -> MemorySession:
        """Return a new session over a fresh copy of the store."""
        return MemorySession(self, new_connection=True)

    @override
    def new_session(self) -> MemorySession:
        return MemorySession(self, new_connection=True)

    @override
    def commit(self, session: SessionProtocol) -> None:
        session.commit()

    @override
    def rollback(self, session: SessionProtocol) -> None:
        session.rollback()

    @override
    def flush(self, session: SessionProtocol) -> None:
        """Check ``session``'s recorded versions, rows and unique keys, and hold the provider lock.

        The lock stays held until the session commits, rolls back or closes.
        The Unit of Work's flush before commit calls it. ``DAO.flush`` and the
        flush for an ``Auto(increment=True)`` key call
        :meth:`_flush_without_hold`, which takes no hold.

        Raises:
            ExpectedVersionError: A recorded version is stale, another
                session changed or deleted a row ``update_all`` wrote, or
                another session committed the unique key of a
                ``*_if_absent`` row whose aggregate holds events.
        """
        typing.cast(MemorySession, session).flush()

    def _flush_without_hold(self, session: SessionProtocol) -> None:
        """Run :meth:`flush`'s checks on ``session`` and take no hold of the provider lock.

        A hold an earlier :meth:`flush` took stays held.
        """
        typing.cast(MemorySession, session)._flush_without_hold()

    @override
    def ping(self) -> bool:
        return True

    @override
    def health(self) -> DatabaseHealth:
        return DatabaseHealth(pool=None)

    @override
    def clear(self) -> None:
        """Remove every record and roll back the active Unit of Work, if any."""
        self._databases = defaultdict(dict)
        self._locks = defaultdict(RLock)
        self._counters = defaultdict(int)

        if current_uow and current_uow.in_progress:
            current_uow.rollback()

    @override
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[BaseDatabaseModel] | None = None,
    ) -> type[DatabaseModelPort]:
        if model_cls is None:
            return self._build_model(entity_cls)
        return self._decorate_model(entity_cls, model_cls)

    def _decorate_model(
        self, entity_cls: type[typing.Any], database_model_cls: type[typing.Any]
    ) -> type[typing.Any]:
        cache_key = _fully_qualified_name(entity_cls)

        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        if issubclass(database_model_cls, MemoryModel):
            return database_model_cls
        else:
            custom_attrs = {
                key: value
                for (key, value) in vars(database_model_cls).items()
                if key not in ["Meta", "__module__", "__doc__", "__weakref__"]
            }

            meta_ = Options()
            meta_.part_of = entity_cls
            meta_.schema_name = getattr(database_model_cls.meta_, "schema_name", None)

            # ``type()`` takes ``__module__`` from the calling frame, which is
            # ``abc`` because ``MemoryModel``'s metaclass is the Protocol one.
            custom_attrs.update(
                {"meta_": meta_, "__module__": __name__, FRAMEWORK_BUILT: True}
            )
            # The user class stays in the bases, so its methods and properties
            # resolve through the MRO.
            metaclass = _model_metaclass(database_model_cls)
            decorated_database_database_model_cls: type[typing.Any] = metaclass(
                database_model_cls.__name__,
                (MemoryModel, database_model_cls),
                custom_attrs,
            )

            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: type[typing.Any]) -> type[typing.Any]:
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)

        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            meta_ = Options()
            meta_.part_of = entity_cls

            attrs = {
                "meta_": meta_,
                "__module__": __name__,
                FRAMEWORK_BUILT: True,
            }
            database_model_cls = type(
                entity_cls.__name__ + "Model", (MemoryModel,), attrs
            )

            self._database_model_classes[cache_key] = database_model_cls

        return database_model_cls

    @override
    def dao_for(
        self, entity_cls: type[typing.Any], model_cls: type[typing.Any]
    ) -> "DictDAO":
        return DictDAO(self, entity_cls, model_cls)

    def _evaluate_lookup(
        self,
        key: str,
        value: typing.Any,
        negated: bool,
        db: dict[typing.Any, typing.Any],
    ) -> dict[typing.Any, typing.Any]:
        """Return the records in ``db`` that match the lookup ``key`` against ``value``.

        When ``value`` is an :class:`~protean.utils.query.F`, each record
        compares with its own value of the named column, as in
        ``retry_count < max_retries``.
        """
        results = {}
        stripped_key, lookup_name = split_lookup_key(key)
        # Every lookup registered on ``MemoryDatabase`` is a ``MemoryLookup``
        # with ``evaluate()``. ``get_lookup`` returns the wider
        # ``type[LookupPort]``, so the cast narrows it.
        lookup_class = cast("type[MemoryLookup]", self.get_lookup(lookup_name))
        null_safe = getattr(lookup_class, "null_safe", False)
        target_is_column = isinstance(value, F)
        target_name = value.name if target_is_column else None
        for record_key, record_value in db.items():
            source_value = record_value[stripped_key]
            target_value = record_value[target_name] if target_is_column else value

            # A comparison against NULL on either side is UNKNOWN in SQL and
            # never matches, even when negated. ``isnull`` is the null_safe
            # exception that intentionally tests for NULL.
            if (source_value is None and not null_safe) or (
                target_is_column and target_value is None
            ):
                match = False
            else:
                result = lookup_class(source_value, target_value).evaluate()
                match = not result if negated else result

            if match:
                results[record_key] = record_value

        return results

    @override
    def raw(self, query: typing.Any, data: typing.Any = None) -> list[typing.Any]:
        """Return the records of every schema that match ``query``.

        ``query`` is a JSON object of equality criteria, such as
        ``{"name": "John"}``. A record matches when it meets every criterion.
        Single quotes in ``query`` are read as double quotes. ``data`` is
        ignored.

        Raises:
            DatabaseError: ``query`` is not valid JSON.
        """
        assert isinstance(query, str)

        conn = self.get_connection()
        items = []

        for schema_name in conn._db["data"]:
            input_db = conn._db["data"][schema_name]
            try:
                query = query.replace("'", '"')
                criteria = json.loads(query)
            except json.JSONDecodeError as exc:
                raise DatabaseError("Query Malformed") from exc

            # A repository without the queried key contributes no items
            with contextlib.suppress(KeyError):
                for key, value in criteria.items():
                    input_db = self._evaluate_lookup(key, value, False, input_db)

                items.extend(list(input_db.values()))

        return items


def _order_key_part(value: typing.Any, is_desc: bool) -> tuple[typing.Any, ...]:
    """Return the sort key one ``order_by`` term gives ``value``.

    Nulls sort last in ascending order and first in descending order, the way
    a database ``ORDER BY`` places them.
    """
    # The first element of the key ranks a null against a non-null value.
    if value is None:
        if is_desc:
            return (0,)
        return (2,)
    if is_desc:
        if isinstance(value, (int, float)):
            return (1, -value)
        # A string or a date cannot be negated.
        return (1, _ReverseCompare(value))
    return (1, value)


def _compound_sort_key(
    item: dict[str, typing.Any], order_by: Sequence[str]
) -> tuple[typing.Any, ...]:
    key_parts: list[tuple[typing.Any, ...]] = []

    for o_key in order_by:
        is_desc = o_key.startswith("-")
        field_name = o_key[1:] if is_desc else o_key
        key_parts.append(_order_key_part(item.get(field_name), is_desc))

    return tuple(key_parts)


class DictDAO(DAOPort, RawQueryDAOPort, BoundedDeletePort, InsertIfAbsentPort):
    """The DAO that reads and writes one entity's records in the in-memory store.

    Args:
        provider: The database that holds the store.
        entity_cls: The entity or aggregate whose records the DAO reads and writes.
        database_model_cls: The model class for the records.
    """

    provider: "MemoryDatabase"

    def __init__(
        self,
        provider: "MemoryDatabase",
        entity_cls: type["BaseEntity"],
        database_model_cls: type[MemoryModel],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = database_model_cls.derive_schema_name()

    @override
    def __repr__(self) -> str:
        return f"DictDAO <{self.entity_cls.__name__}>"

    def _identifier(self, model_obj: dict[str, typing.Any]) -> typing.Any:
        id_fld = id_field(self.entity_cls)
        assert id_fld is not None and id_fld.field_name is not None
        return model_obj[self._storage_key(id_fld.field_name)]

    def _set_auto_fields(
        self, session: MemorySession, model_obj: dict[str, typing.Any]
    ) -> dict[str, typing.Any]:
        """Fill each empty auto-increment field with the next number, starting at 1.

        When a field already holds a number, the method moves the field's counter
        up to it, so a later empty save never reuses it.
        """
        counters = session._db["counters"]
        # The read and the write of a counter must not interleave with another
        # thread's. The lock is reentrant, so a caller that holds it can call this.
        with session._db["lock"]:
            for field_name in self._auto_increment_field_names():
                storage_key = self._storage_key(field_name)
                if model_obj.get(storage_key) is None:
                    counter_key = f"{self.schema_name}_{field_name}"
                    counters[counter_key] += 1
                    model_obj[storage_key] = counters[counter_key]
            self._advance_auto_counters(session, model_obj)

        return model_obj

    def _auto_increment_field_names(self) -> list[str]:
        return [
            field_name
            for field_name, field_obj in fields(self.entity_cls).items()
            if getattr(field_obj, "increment", False)
        ]

    def _advance_auto_counters(
        self, session: MemorySession, model_obj: dict[str, typing.Any]
    ) -> None:
        """Move each auto-increment counter up to the number its field holds.

        The caller holds the provider lock. A number below the counter leaves it
        unchanged.
        """
        counters = session._db["counters"]
        for field_name in self._auto_increment_field_names():
            value = model_obj.get(self._storage_key(field_name))
            # ``bool`` subclasses ``int``, and ``True`` is not a sequence number.
            if isinstance(value, int) and not isinstance(value, bool):
                counter_key = f"{self.schema_name}_{field_name}"
                counters[counter_key] = max(counters[counter_key], value)

    def _storage_key(self, field_name: str) -> str:
        """Return the record key that an index field name is stored under.

        Records are keyed by attribute name, which already includes
        ``referenced_as``. An :class:`~protean.core.index.Index` declares field
        names. The two differ for value-object and association attributes.
        """
        field_obj = fields(self.entity_cls).get(field_name)
        # Only an unbound field lacks ``attribute_name``, which
        # ``__set_name__`` sets.
        if field_obj is not None and field_obj.attribute_name is not None:
            return field_obj.attribute_name
        # The name is already an attribute name, such as a value-object shadow
        # attribute.
        return field_name

    def _unique_index_collision(
        self,
        model_obj: dict[str, typing.Any],
        records: dict[typing.Any, typing.Any],
        identifier: typing.Any,
    ) -> tuple[Index, list[typing.Any]] | None:
        """Find a unique index on which ``model_obj`` collides with a record.

        Checks each ``Index(unique=True)`` declared on the entity against
        ``records``, and returns the first index that collides, with
        ``model_obj``'s values for it. The record stored under ``identifier``
        is skipped, so re-saving a row does not collide with itself. A unique
        index with a ``where`` predicate is not enforced. NULLs are distinct:
        when any indexed value in ``model_obj`` is ``None``, that index never
        collides.
        """
        # Partial (predicate) indexes are advisory in memory, so
        # ``_unique_key_indexes`` leaves them out. Enforcing a partial unique
        # index globally would reject rows that are valid on PostgreSQL/SQLite,
        # where the `where` predicate excludes them from the constraint.
        for index in _unique_key_indexes(self.entity_cls):
            keys = [self._storage_key(f) for f in index.fields]
            values = [model_obj.get(k) for k in keys]

            if any(v is None for v in values):
                continue

            if any(
                record_id != identifier
                and all(record.get(k) == v for k, v in zip(keys, values, strict=False))
                for record_id, record in records.items()
            ):
                return index, values
        return None

    def _check_unique_indexes(
        self,
        model_obj: dict[str, typing.Any],
        records: dict[typing.Any, typing.Any],
        identifier: typing.Any,
    ) -> None:
        """Raise if ``model_obj`` collides with another record on a unique index.

        Uses the rules of :meth:`_unique_index_collision`. ``update_all`` and
        the claim do not run this check.

        Raises:
            ValidationError: Keyed by the index's field names joined with ``_``.
        """
        collision = self._unique_index_collision(model_obj, records, identifier)
        if collision is None:
            return
        index, values = collision
        fields_desc = ", ".join(index.fields)
        values_desc = ", ".join(repr(v) for v in values)
        raise ValidationError(
            {
                "_".join(index.fields): [
                    (
                        f"{self.entity_cls.__name__} with "
                        f"({fields_desc}) ({values_desc}) is already present."
                    )
                ]
            }
        )

    def _committed_rows(
        self, db: dict[str, typing.Any]
    ) -> dict[typing.Any, typing.Any]:
        """Return the committed rows of this schema that the session did not change.

        ``db`` is the session store. The method leaves out each row the session
        wrote or deleted. ``db`` holds those rows.
        """
        return {
            record_id: record
            for record_id, record in self.provider._databases.get(
                self.schema_name, {}
            ).items()
            if (self.schema_name, record_id) not in db["ops"]
        }

    def _key_taken(
        self, db: dict[str, typing.Any], model_obj: dict[str, typing.Any]
    ) -> bool:
        """Return whether another row holds a unique key of ``model_obj``.

        The check reads the committed store and the session copy ``db``. The
        committed store also shows rows committed by other sessions since this
        session started. A row in the session copy holds its key even after
        another session deletes it. ``insert`` and ``update`` check the key
        against that same copy.
        """
        identifier = self._identifier(model_obj)
        return any(
            self._unique_index_collision(model_obj, records, identifier) is not None
            for records in (self._committed_rows(db), db["data"][self.schema_name])
        )

    def _drop_at_commit_if_key_taken(
        self, session: MemorySession, model_obj: dict[str, typing.Any]
    ) -> None:

        def staged_key_taken(
            record: dict[str, typing.Any], records: dict[typing.Any, typing.Any]
        ) -> bool:
            return self._unique_index_collision(record, records, None) is not None

        def stored_identifier(entity: typing.Any) -> typing.Any:
            return self._identifier(self.database_model_cls.from_entity(entity))

        # Register under the identifier the write assigned, which an
        # ``Auto(increment=True)`` field only has after ``insert``. The flush
        # and the commit check the record as last written, after any later
        # write in this session.
        session.write_if_absent(
            self.schema_name,
            self._identifier(model_obj),
            staged_key_taken,
            self.entity_cls,
            stored_identifier,
        )

    @override
    def insert_if_absent(self, session: SessionProtocol, model: typing.Any) -> bool:
        """Check the unique keys and write ``model`` as a new row.

        The check and the write run under the provider lock. The check reads
        both the committed store and this session's copy of it, as
        :meth:`_key_taken` states.

        Inside a Unit of Work the row is only staged. Another session can
        commit a row with the same key first. When this row's aggregate holds
        events, the session's flush then raises ``ExpectedVersionError``.
        Otherwise the commit drops this row, keeps the other, and records the
        dropped row in the session's ``dropped_rows``.
        """
        memory_session = cast(MemorySession, session)
        with memory_session._db["lock"]:
            if self._key_taken(memory_session._db, model):
                return False
            self.insert(session, model)
            self._drop_at_commit_if_key_taken(memory_session, model)
        return True

    @override
    def update_if_absent(
        self,
        session: SessionProtocol,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> bool:
        """Check the unique keys and write ``model`` over its row, as :meth:`insert_if_absent` does."""
        memory_session = cast(MemorySession, session)
        with memory_session._db["lock"]:
            if self._key_taken(memory_session._db, model):
                return False
            self.update(session, model, expected_version=expected_version)
            self._drop_at_commit_if_key_taken(memory_session, model)
        return True

    @override
    def insert(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        memory_session = cast(MemorySession, session)

        with memory_session._db["lock"]:
            model_obj = self._set_auto_fields(memory_session, model)
            identifier = self._identifier(model_obj)
            self._check_unique_indexes(
                model_obj, memory_session._db["data"][self.schema_name], identifier
            )
            memory_session.write(self.schema_name, identifier, model_obj, is_new=True)

        return model_obj

    def _filter_items(
        self,
        criteria: Q,
        db: dict[typing.Any, typing.Any],
        negated: bool = False,
    ) -> dict[typing.Any, typing.Any]:
        """Return the records in ``db`` that match ``criteria``.

        With ``negated`` set, return the records that match ``NOT criteria``
        instead.
        """
        # The negation is pushed down to each condition (De Morgan): ``NOT``
        # flips the connector, and a condition is negated when exactly one of
        # the outer negation and this node's own negation applies. A negated
        # comparison never matches NULL, and a negated ``isnull`` flips
        # plainly because SQL never evaluates ``IS NULL`` to UNKNOWN, so the
        # result equals SQL's three-valued ``NOT`` of the whole expression.
        child_negated = negated != criteria.negated
        is_and = (criteria.connector == criteria.AND) != negated

        if is_and:
            input_db = db
            for child in criteria.children:
                input_db = self._filter_child(child, input_db, child_negated)
            return input_db

        input_db = {}
        for child in criteria.children:
            input_db = {**input_db, **self._filter_child(child, db, child_negated)}
        return input_db

    def _filter_child(
        self,
        child: typing.Any,
        db: dict[typing.Any, typing.Any],
        negated: bool,
    ) -> dict[typing.Any, typing.Any]:
        if isinstance(child, Q):
            return self._filter_items(child, db, negated)
        return self.provider._evaluate_lookup(child[0], child[1], negated, db)

    @override
    def filter(
        self,
        session: SessionProtocol,
        criteria: Q,
        *,
        offset: int = 0,
        limit: int = 10,
        order_by: Sequence[str] = (),
        with_total: bool = True,
        fields: Sequence[str] | None = None,
    ) -> ResultSet:
        """Return one page of the records that match ``criteria``, as whole records.

        The store keeps whole records in process, so selecting ``fields`` would
        save no fetch cost. The caller selects the fields when it builds
        ``Record`` objects with ``to_records``.
        """
        conn = cast(MemorySession, session)

        if criteria.children:
            items = list(
                self._filter_items(
                    criteria, conn._db["data"][self.schema_name]
                ).values()
            )
        else:
            items = list(conn._db["data"][self.schema_name].values())

        if order_by:
            items = sorted(items, key=lambda item: _compound_sort_key(item, order_by))

        # A ``limit`` of 0 returns every record after ``offset``.
        returned = items[offset : offset + limit] if limit else items[offset:]
        result = ResultSet(
            offset=offset,
            limit=limit,
            total=len(items) if with_total else len(returned),
            items=returned,
        )

        return result

    @override
    def update(
        self,
        session: SessionProtocol,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> typing.Any:
        conn = cast(MemorySession, session)
        model_obj = model
        identifier = self._identifier(model_obj)
        with conn._db["lock"]:
            if identifier not in conn._db["data"][self.schema_name]:
                raise ObjectNotFoundError(
                    f"`{self.__class__.__name__}` object with identifier {identifier} "
                    f"does not exist."
                )

            # This check against the session snapshot catches a stale write
            # early, in the sequential case. ``MemorySession.commit`` checks the
            # live store again for the concurrent case. Of two writers that
            # both pass here, the stale one raises there.
            if expected_version is not None:
                stored = conn._db["data"][self.schema_name][identifier]
                stored_version = stored.get("_version")
                if stored_version != expected_version:
                    raise ExpectedVersionError(
                        f"Wrong expected version: {expected_version} "
                        f"(Aggregate: {self.entity_cls.__name__}({identifier}), "
                        f"Version: {stored_version})"
                    )
                conn.record_version_check(
                    self.schema_name, identifier, expected_version
                )

            # The relational adapters enforce a unique index in the database.
            # This check gives the same result.
            self._check_unique_indexes(
                model_obj, conn._db["data"][self.schema_name], identifier
            )

            self._advance_auto_counters(conn, model_obj)
            conn.write(self.schema_name, identifier, model_obj)

        return model_obj

    @override
    def update_all(
        self, session: SessionProtocol, criteria: Q, values: Mapping[str, typing.Any]
    ) -> int:
        conn = cast(MemorySession, session)

        items = self._filter_items(criteria, conn._db["data"][self.schema_name])

        update_count = 0
        with conn._db["lock"]:
            for key in items:
                # A new dict, because after a commit the live store can hold
                # the session copy's own dict.
                item = {**items[key], **values}
                self._advance_auto_counters(conn, item)
                conn.write(self.schema_name, key, item)
                conn.record_row_check(self.schema_name, key)

                update_count += 1

        return update_count

    @override
    def claim_lock(self) -> RLock:
        """Return the provider lock that serializes claims, bounded deletes and ``update_all``.

        The memory store has no row locks, and its ``update_all`` reads and
        then writes. A claim holds this lock across its read and its write, so
        claimers in one process run one at a time. Outside a Unit of Work,
        ``DAO.update_all`` takes the lock before its session copies the store.
        It holds the lock until the session commits. No claim can then commit between its
        match and its write. Inside a Unit of Work, the write commits with the
        Unit of Work, after the lock is released. The flush or commit then
        raises :class:`~protean.exceptions.ExpectedVersionError` when another
        session changed or deleted a written row in the meantime.

        The lock is reentrant. :meth:`MemorySession.commit` takes it again on
        the same thread while a claim or ``update_all`` holds it.
        """
        return self.provider._locks[self.provider.name]

    @override
    def delete(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        conn = cast(MemorySession, session)
        model_obj = model
        identifier = self._identifier(model_obj)
        with conn._db["lock"]:
            if identifier not in conn._db["data"][self.schema_name]:
                raise ObjectNotFoundError(
                    f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                    f"does not exist."
                )

            conn.delete(self.schema_name, identifier)

        return model_obj

    @override
    def count(self, session: SessionProtocol, criteria: Q) -> int:
        conn = cast(MemorySession, session)

        records = conn._db["data"].get(self.schema_name, {})
        if criteria.children:
            return len(self._filter_items(criteria, records))
        return len(records)

    @override
    def delete_top(
        self,
        session: SessionProtocol,
        criteria: Q,
        limit: int,
        order_by: str | None = None,
    ) -> int:
        """Delete up to ``limit`` matching rows under the provider lock.

        No concurrent writer can remove or insert rows between the match and
        the delete, as :meth:`claim_lock` guarantees for a claim.
        """
        conn = cast(MemorySession, session)

        with conn._db["lock"]:
            records = conn._db["data"].get(self.schema_name, {})
            # Without criteria, ``matched`` is the store dict itself, with no
            # copy. The keys are listed before the deletes, all under the lock.
            matched = (
                self._filter_items(criteria, records) if criteria.children else records
            )

            keys = list(matched.keys())
            if order_by:
                field_name = order_by.lstrip("-")
                keys.sort(
                    key=lambda k: matched[k].get(field_name),
                    reverse=order_by.startswith("-"),
                )

            to_delete = keys[:limit]
            for identifier in to_delete:
                conn.delete(self.schema_name, identifier)

        return len(to_delete)

    @override
    def delete_all(self, session: SessionProtocol, criteria: Q | None = None) -> int:
        conn = cast(MemorySession, session)
        items: dict[typing.Any, typing.Any] | list[typing.Any] = []

        if criteria:
            items = self._filter_items(criteria, conn._db["data"][self.schema_name])

            with conn._db["lock"]:
                for identifier in items:
                    conn.delete(self.schema_name, identifier)
        else:
            # Each record is deleted on its own. The commit merge then removes
            # exactly the records this session saw. Dropping the whole schema
            # would also remove records another session inserted concurrently.
            with conn._db["lock"]:
                items = list(conn._db["data"].get(self.schema_name, {}))
                for identifier in items:
                    conn.delete(self.schema_name, identifier)

        return len(items)

    @override
    def raw(
        self, session: SessionProtocol, query: typing.Any, data: typing.Any = None
    ) -> ResultSet:
        """Run ``query`` through :meth:`MemoryDatabase.raw`.

        Raises:
            IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
            NotSupportedError: ``data`` is a mapping that is not empty.
        """
        if data is not None and not isinstance(data, Mapping):
            raise IncorrectUsageError(
                "`data` for a raw query must be a mapping of placeholder names "
                f"to values, not {type(data).__name__}"
            )
        if data:
            raise NotSupportedError(
                "The memory adapter cannot bind `data` to a raw query. Its query is "
                "a JSON object of criteria and has no placeholders."
            )
        items = self.provider.raw(query, data)
        return ResultSet(offset=1, limit=len(items), total=len(items), items=items)

    @override
    def has_table(self) -> bool:
        return True


class MemoryLookup(LookupPort):
    """The base class for the memory lookups.

    A subclass implements ``evaluate()``, which compares ``source`` with
    ``target`` in Python, with no string building and no ``eval()``.

    Args:
        source: The stored value.
        target: The filter value.
        database_model_cls: The model class of the queried records.
    """

    def __init__(
        self,
        source: typing.Any,
        target: typing.Any,
        *,
        database_model_cls: type[DatabaseModelPort] | None = None,
    ) -> None:
        self.source, self.target = source, target
        self.database_model_cls = database_model_cls

    def _coerce(self, value: typing.Any) -> typing.Any:
        """Coerce UUID/datetime/date to str for comparison."""
        if isinstance(value, (UUID, datetime, date)):
            return str(value)
        return value

    def _coerce_pair(
        self, source: typing.Any, target: typing.Any
    ) -> tuple[typing.Any, typing.Any]:
        """Coerce a stored value and a filter value so they compare correctly.

        Two datetimes compare as UTC instants, with a naive value read as UTC.
        Any other pair, including a datetime against an ISO string, compares
        in the string form ``_coerce`` gives.
        """
        if isinstance(source, datetime) and isinstance(target, datetime):
            return (
                ensure_utc_aware(source).astimezone(UTC),
                ensure_utc_aware(target).astimezone(UTC),
            )
        return self._coerce(source), self._coerce(target)

    def _matches(self, source: typing.Any, target: typing.Any) -> bool:
        source, target = self._coerce_pair(source, target)
        return bool(source == target)

    def evaluate(self) -> bool:
        """Return whether ``source`` matches ``target``."""
        raise NotImplementedError


@MemoryDatabase.register_lookup
class Exact(MemoryLookup):
    """Matches a stored value equal to the filter value."""

    lookup_name = "exact"

    @override
    def evaluate(self) -> bool:
        return self._matches(self.source, self.target)


@MemoryDatabase.register_lookup
class IExact(MemoryLookup):
    """Matches a stored value equal to the filter value, ignoring case."""

    lookup_name = "iexact"

    @override
    def evaluate(self) -> bool:
        return str(self.source).lower() == str(self.target).lower()


@MemoryDatabase.register_lookup
class Contains(MemoryLookup):
    """Matches a stored value that contains the filter value.

    A stored list or set matches a filter list when it holds every item of the
    filter list. Otherwise the filter value must be ``in`` the stored value, so
    a stored string matches a substring.
    """

    lookup_name = "contains"

    @override
    def evaluate(self) -> bool:
        if isinstance(self.source, (list, tuple, set, frozenset)) and isinstance(
            self.target, (list, tuple)
        ):
            # Each pair goes through ``_matches``, as in ``Any``, so a UUID or a
            # datetime item compares in the same form there.
            return all(
                any(self._matches(x, t) for x in self.source) for t in self.target
            )
        return self._coerce(self.target) in self._coerce(self.source)


@MemoryDatabase.register_lookup
class IContains(MemoryLookup):
    """Matches a stored value that contains the filter value, ignoring case."""

    lookup_name = "icontains"

    @override
    def evaluate(self) -> bool:
        return str(self.target).lower() in str(self.source).lower()


@MemoryDatabase.register_lookup
class Startswith(MemoryLookup):
    """Matches a stored value that starts with the filter value."""

    lookup_name = "startswith"

    @override
    def evaluate(self) -> bool:
        return str(self._coerce(self.source)).startswith(str(self._coerce(self.target)))


@MemoryDatabase.register_lookup
class Endswith(MemoryLookup):
    """Matches a stored value that ends with the filter value."""

    lookup_name = "endswith"

    @override
    def evaluate(self) -> bool:
        return str(self._coerce(self.source)).endswith(str(self._coerce(self.target)))


@MemoryDatabase.register_lookup
class GreaterThan(MemoryLookup):
    """Matches a stored value greater than the filter value."""

    lookup_name = "gt"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source > target)


@MemoryDatabase.register_lookup
class GreaterThanOrEqual(MemoryLookup):
    """Matches a stored value greater than or equal to the filter value."""

    lookup_name = "gte"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source >= target)


@MemoryDatabase.register_lookup
class LessThan(MemoryLookup):
    """Matches a stored value less than the filter value."""

    lookup_name = "lt"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source < target)


@MemoryDatabase.register_lookup
class LessThanOrEqual(MemoryLookup):
    """Matches a stored value less than or equal to the filter value."""

    lookup_name = "lte"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source <= target)


@MemoryDatabase.register_lookup
class In(MemoryLookup):
    """Matches a stored value equal to the filter value or to an item of a filter list."""

    lookup_name = "in"

    @override
    def evaluate(self) -> bool:
        target = (
            self.target if isinstance(self.target, (list, tuple)) else [self.target]
        )
        return any(self._matches(self.source, t) for t in target)


@MemoryDatabase.register_lookup
class Any(MemoryLookup):
    """Matches when an item of the stored list equals an item of the filter list."""

    lookup_name = "any"

    @override
    def evaluate(self) -> bool:
        source = (
            self.source if isinstance(self.source, (list, tuple)) else [self.source]
        )
        target = (
            self.target if isinstance(self.target, (list, tuple)) else [self.target]
        )
        # List items such as dicts from ``List(content_type=dict)`` or
        # serialized value objects are not hashable. The check therefore
        # compares pairs by equality.
        return any(self._matches(x, t) for x in source for t in target)


@MemoryDatabase.register_lookup
class Overlap(Any):
    """Matches when the stored list shares at least one item with the filter list.

    It runs the same test as :class:`Any`. Unhashable items such as dicts
    work. The separate name matches the SQLAlchemy adapter, where ``overlap``
    maps to the native array ``&&`` operator.
    """

    lookup_name = "overlap"


@MemoryDatabase.register_lookup
class IsNull(MemoryLookup):
    """Matches ``IS NULL`` or ``IS NOT NULL``.

    ``Q(field__isnull=True)`` matches rows where ``field`` is ``None``.
    ``Q(field__isnull=False)`` matches rows where ``field`` is not ``None``.
    """

    lookup_name = "isnull"
    null_safe = True

    @override
    def evaluate(self) -> bool:
        return self.source is None if self.target else self.source is not None


def register() -> None:
    """Register the memory database as ``memory``.

    The database needs no external package.
    """
    databases.register("memory", "protean.adapters.database.memory.MemoryDatabase")


_PORT_CHECK: type[DatabasePort] = MemoryDatabase
_MODEL_PORT_CHECK: type[DatabaseModelPort] = MemoryModel
_DAO_PORT_CHECK: type[DAOPort] = DictDAO

"""Implementation of a dictionary based repository"""

import contextlib
import copy
import json
import typing
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from itertools import count
from threading import RLock
from typing import TYPE_CHECKING, cast
from uuid import UUID

from typing_extensions import override

from protean.core.database_model import BaseDatabaseModel
from protean.core.index import Index
from protean.core.queryset import ResultSet
from protean.exceptions import (
    DatabaseError,
    ExpectedVersionError,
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
    BaseDatabase,
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SessionProtocol,
)
from protean.utils import _fully_qualified_name, ensure_utc_aware, occ_trace
from protean.utils.container import Options
from protean.utils.globals import current_uow
from protean.utils.query import F, Q, split_lookup_key
from protean.utils.reflection import fields, id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain


class _ReverseCompare:
    """Helper class to reverse comparison order for descending sorts"""

    def __init__(self, value: typing.Any) -> None:
        self.value = value

    def __lt__(self, other: typing.Any) -> bool:
        if isinstance(other, _ReverseCompare):
            # Both are reverse, so flip the comparison
            return bool(self.value > other.value)
        # Comparing with non-reverse value should not happen in our context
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
    """A model for the dictionary repository"""

    @classmethod
    @override
    def _get_value(cls, item: dict[str, typing.Any], key: str) -> typing.Any:
        return item[key]

    @classmethod
    @override
    def from_entity(cls, entity: typing.Any) -> dict[str, typing.Any]:
        """Convert the entity to a dictionary record"""
        return cls._entity_to_dict(entity)


def _model_metaclass(database_model_cls: type[typing.Any]) -> type[typing.Any]:
    """The metaclass for a class that derives from both ``MemoryModel`` and
    ``database_model_cls``."""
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
    # Compare: every recorded version must still match the live store.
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


def _record_committed_versions(
    live: dict[str, typing.Any], checks: dict[tuple[str, typing.Any], int]
) -> None:
    """When OCC tracing is active, record a ``committed`` entry for each
    checked record still in ``live``."""
    if occ_trace.is_active():
        # Every checked record merged cleanly, so this writer committed.
        # Read the stored version back from the live store after the merge
        # (raw, still under the lock), rather than assuming ``base + 1``.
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

    :meth:`commit` checks each recorded version against the live store, then
    merges only the changed records into it. A stale write raises
    :class:`~protean.exceptions.ExpectedVersionError`. Sessions that change
    different records do not overwrite each other.
    """

    # Heterogeneous session store:
    #   ``data``           the deep-copied databases this session reads/writes
    #   ``lock``           a reentrant lock shared per provider
    #   ``counters``       auto-increment counters
    #   ``ops``            pending changeset ``(schema, identifier)`` -> "write"
    #                      | "delete"; last op per record wins
    #   ``version_checks`` ``(schema, identifier)`` -> expected ``_version`` the
    #                      live store must still hold for the commit to apply
    #   ``if_absent``      ``(schema, identifier)`` -> a check that tells whether
    #                      a live record holds the row's unique key; the commit
    #                      drops a row ``DictDAO``'s ``*_if_absent`` members
    #                      wrote when a record that holds its key was
    #                      committed first
    #   ``dropped``        ``(schema, identifier)`` of each row the latest
    #                      commit dropped that way; a commit resets it
    #   ``flush_held``     ``True`` while a passed :meth:`flush` holds ``lock``
    #                      for this thread until commit, rollback or close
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
            # Snapshot under the lock: ``commit`` now mutates the live store in
            # place (a per-record merge, not a wholesale replacement), so an
            # unlocked deepcopy could iterate a dict another thread's commit is
            # resizing and raise "dictionary changed size during iteration". The
            # lock is reentrant, so taking it here is safe even when the caller
            # (e.g. a claim under ``claim_lock``) already holds it on this thread.
            with lock:
                data = copy.deepcopy(self._provider._databases)
            self._db = {
                "data": data,
                "lock": lock,
                "counters": self._provider._counters,
                "ops": {},
                "version_checks": {},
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

        The single entry point for creating/updating a record, so a mutation of
        the session copy is always paired with the tracking ``commit`` needs.
        ``is_new=True`` marks a record this session *created* (an insert), which
        exempts it from the commit-time version check: it has no prior version in
        the live store to match, so ``None`` there is expected, not a conflict.
        """
        self._db["data"][schema][identifier] = record
        self._db["ops"][(schema, identifier)] = "write"
        if is_new:
            self._db["created"].add((schema, identifier))

    def delete(self, schema: str, identifier: typing.Any) -> None:
        """Drop ``identifier`` from the session copy and mark it for the merge."""
        self._db["data"][schema].pop(identifier, None)
        self._db["ops"][(schema, identifier)] = "delete"

    def record_version_check(
        self, schema: str, identifier: typing.Any, expected_version: int
    ) -> None:
        """Record the version the live store must still hold for a safe commit.

        Keeps the *first* expected version seen for a record (via
        ``setdefault``): if the same aggregate is updated twice in one session,
        the version the live store must match is the one it had when the session
        started, not the intermediate version produced by the first update.

        A record this session created (then updated in the same session) is
        skipped: it is not yet in the live store, so there is no prior version
        to compare against — checking would spuriously conflict on the ``None``.
        """
        if (schema, identifier) in self._db["created"]:
            return
        self._db["version_checks"].setdefault((schema, identifier), expected_version)

    def write_if_absent(
        self,
        schema: str,
        identifier: typing.Any,
        key_taken: typing.Callable[
            [dict[str, typing.Any], dict[typing.Any, typing.Any]], bool
        ],
    ) -> None:
        """Make the commit drop the written record ``identifier`` when
        ``key_taken`` finds a live record that holds its unique key.

        ``key_taken`` receives the record as this session last wrote it, and
        the live records of ``schema`` that this session neither wrote nor
        deleted.
        """
        self._db["if_absent"][(schema, identifier)] = key_taken

    @property
    def dropped_rows(self) -> frozenset[tuple[str, typing.Any]]:
        """The ``(schema, identifier)`` of each row that the latest
        :meth:`commit` dropped because a live record held its unique key."""
        return frozenset(self._db["dropped"])

    def _clear_changeset(self) -> None:
        self._db["ops"].clear()
        self._db["version_checks"].clear()
        self._db["created"].clear()
        self._db["if_absent"].clear()

    def _drop_rows_whose_key_is_taken(self, live: dict[str, typing.Any]) -> None:
        """Drop each row written by an ``*_if_absent`` member whose unique key a live
        record now holds. Another session committed that record after this
        session checked the key."""
        ops = self._db["ops"]
        for (schema, identifier), key_taken in self._db["if_absent"].items():
            if ops.get((schema, identifier)) != "write":
                continue
            others = {
                record_id: record
                for record_id, record in live.get(schema, {}).items()
                if (schema, record_id) not in ops
            }
            if key_taken(self._db["data"][schema][identifier], others):
                del ops[(schema, identifier)]
                self._db["data"][schema].pop(identifier, None)
                self._db["dropped"].add((schema, identifier))

    def flush(self) -> None:
        """Check the recorded versions and hold the provider lock until
        :meth:`commit`, :meth:`rollback` or :meth:`close`.

        Changes nothing in the store. A Unit of Work calls it before it appends
        events, so a stale write fails before any event is durable, and no
        other session can commit between this check and :meth:`commit`.

        Raises:
            ExpectedVersionError: A recorded version is stale. The lock is
                released before the error propagates.
        """
        lock = self._db["lock"]
        lock.acquire()
        try:
            _refuse_stale_versions(
                self._provider._databases, self._db["version_checks"]
            )
        except BaseException:
            lock.release()
            # A failed flush after a passed one also drops the earlier hold.
            self._release_flush_hold()
            raise
        if self._db["flush_held"]:
            # A second flush keeps the single hold the first one took.
            lock.release()
        self._db["flush_held"] = True

    def _release_flush_hold(self) -> None:
        if self._db["flush_held"]:
            self._db["flush_held"] = False
            self._db["lock"].release()

    def commit(self) -> None:
        """Validate optimistic-concurrency versions and merge changes to the store.

        Runs the version checks and the merge together under the provider lock,
        so the whole compare-and-set is atomic with respect to other sessions'
        commits. A version mismatch raises :class:`ExpectedVersionError` and
        leaves the live store untouched. Either way, the commit releases the
        lock a passed :meth:`flush` holds.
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

            self._drop_rows_whose_key_is_taken(live)

            # Set: merge this session's changes into the live store record by
            # record, so concurrent writes to other records are preserved.
            for (schema, identifier), op in self._db["ops"].items():
                if op == "write":
                    live[schema][identifier] = data[schema][identifier]
                elif schema in live:  # op == "delete"
                    live[schema].pop(identifier, None)

            _record_committed_versions(live, checks)

            # Clear the changeset so a repeated commit is a no-op.
            self._clear_changeset()

    def rollback(self) -> None:
        # Changes live only in this session's ``data`` copy and its pending
        # changeset until ``commit`` publishes them, so discarding the changeset
        # (never applying it) is the rollback.
        self._clear_changeset()
        self._release_flush_hold()

    def close(self) -> None:
        self._release_flush_hold()


class MemoryDatabase(BaseDatabase, RawQueryDatabasePort):
    """Database adapter that keeps data in memory, in Python dicts."""

    database_type = "memory"

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """Basic storage, simulated transactions, real optimistic locking, bounded
        deletes, and writes that skip a row whose unique key is taken.

        ``OPTIMISTIC_LOCKING`` is a genuine guarantee here, not just for the
        sequential case: on the version-guarded write path (``repository.add``
        and the DAO's ``update()``, both through ``save()``),
        :meth:`MemorySession.commit` validates the aggregate version against the
        live store under the provider lock, so two overlapping writers of the
        same aggregate cannot both succeed — the stale one raises
        :class:`~protean.exceptions.ExpectedVersionError`. The aggregate root is
        the concurrency boundary, so independent child changes are guarded only
        through the root's version; see ``docs/reference/guarantees.md``.
        """
        return (
            DatabaseCapabilities.IN_MEMORY
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, typing.Any]
    ) -> None:
        super().__init__(name, domain, config)

        # Global in-memory store of dict data.
        self._databases: dict[str, dict[typing.Any, typing.Any]] = defaultdict(dict)
        # Reentrant so a method that already holds the lock (e.g. a claim) can
        # call through to a standalone ``commit`` — which re-acquires it — in the
        # same thread without deadlocking.
        self._locks: dict[str, RLock] = defaultdict(RLock)
        self._counters: dict[str, count[int]] = defaultdict(count)

        # A temporary cache of already constructed model classes
        self._database_model_classes: dict[str, type[typing.Any]] = {}

    @override
    def get_session(self) -> MemorySession:
        """Return a session object

        For Dictionary Repo, a session translates to a copy of the
        `database`. All transactions on the Provider's repositories
        are committed on this copy of the database.
        """
        return MemorySession(self)

    @override
    def get_connection(self, session_cls: typing.Any = None) -> MemorySession:
        """Return the dictionary database object"""
        return MemorySession(self, new_connection=True)

    @override
    def new_session(self) -> MemorySession:
        """Return a session over a new copy of the store, for one standalone
        operation."""
        return MemorySession(self, new_connection=True)

    @override
    def commit(self, session: SessionProtocol) -> None:
        """Merge ``session``'s changes into the store.

        Raises:
            ExpectedVersionError: A row the session version-checked was
                changed by another session's commit.
        """
        session.commit()

    @override
    def rollback(self, session: SessionProtocol) -> None:
        """Discard ``session``'s changes."""
        session.rollback()

    @override
    def flush(self, session: SessionProtocol) -> None:
        """Check ``session``'s recorded versions and hold the provider lock
        until the session commits, rolls back or closes.

        Raises:
            ExpectedVersionError: A recorded version is stale.
        """
        typing.cast(MemorySession, session).flush()

    @override
    def ping(self) -> bool:
        """Always `True`: the store lives in this process."""
        return True

    @override
    def health(self) -> DatabaseHealth:
        """A health record without a pool: the memory store keeps none."""
        return DatabaseHealth(pool=None)

    @override
    def clear(self) -> None:
        """Remove every record and roll back the active Unit of Work, if any."""
        self._databases = defaultdict(dict)
        self._locks = defaultdict(RLock)
        self._counters = defaultdict(count)

        # Discard any active Unit of Work
        if current_uow and current_uow.in_progress:
            current_uow.rollback()

    @override
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[BaseDatabaseModel] | None = None,
    ) -> type[DatabaseModelPort]:
        """The memory model for `entity_cls`, decorating `model_cls` when given."""
        if model_cls is None:
            return self._build_model(entity_cls)
        return self._decorate_model(entity_cls, model_cls)

    def _decorate_model(
        self, entity_cls: type[typing.Any], database_model_cls: type[typing.Any]
    ) -> type[typing.Any]:
        cache_key = _fully_qualified_name(entity_cls)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        # If `database_model_cls` is already subclassed from MemoryModel,
        #   this method call is a no-op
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

            # ``type()`` takes ``__module__`` from the calling frame, which is
            # ``abc`` because ``MemoryModel``'s metaclass is the Protocol one.
            custom_attrs.update({"meta_": meta_, "__module__": __name__})
            # User class is in the MRO; custom methods/properties resolve via standard Python MRO
            metaclass = _model_metaclass(database_model_cls)
            decorated_database_database_model_cls: type[typing.Any] = metaclass(
                database_model_cls.__name__,
                (MemoryModel, database_model_cls),
                custom_attrs,
            )

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: type[typing.Any]) -> type[typing.Any]:
        """Return associated, fully-baked Model class"""
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            meta_ = Options()
            meta_.part_of = entity_cls

            attrs = {
                "meta_": meta_,
                "__module__": __name__,
            }
            # Auto-generated model; no user-defined attributes to carry over
            database_model_cls = type(
                entity_cls.__name__ + "Model", (MemoryModel,), attrs
            )

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = database_model_cls

        # Set Entity Class as a class level attribute for the Model, to be able to reference later.
        return database_model_cls

    @override
    def dao_for(
        self, entity_cls: type[typing.Any], model_cls: type[typing.Any]
    ) -> "DictDAO":
        """Return the adapter DAO for ``entity_cls``."""
        return DictDAO(self, entity_cls, model_cls)

    def _evaluate_lookup(
        self,
        key: str,
        value: typing.Any,
        negated: bool,
        db: dict[typing.Any, typing.Any],
    ) -> dict[typing.Any, typing.Any]:
        """Extract values from DB that match the given criteria.

        When ``value`` is an :class:`~protean.utils.query.F`, the right-hand
        side is resolved per record to the referenced column, enabling
        column-to-column comparisons (e.g. ``retry_count < max_retries``).
        """
        results = {}
        stripped_key, lookup_name = split_lookup_key(key)
        # Every lookup registered on ``MemoryDatabase`` is a ``MemoryLookup``
        # (they implement ``evaluate()``); ``get_lookup`` returns the wider
        # ``type[LookupPort]``, so narrow to the concrete memory lookup here.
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
        """Run raw queries on the memory database.

        As an example of running ``raw`` queries on a Dict repository, we will run the query
        on all possible schemas, and return all results.

        For this stand-in repository, the query string is a json string that contains kwargs
        criteria with straight-forward equality checks. Individual criteria are always AND-ed
        and the result is always a subset of the full repository.

        We will ignore the `data` parameter for this kind of repository.
        """
        assert isinstance(query, str)

        conn = self.get_connection()
        items = []

        for schema_name in conn._db["data"]:
            input_db = conn._db["data"][schema_name]
            try:
                # Ensures that the string contains double quotes around keys and values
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
    """The sort key one ``order_by`` term gives ``value``.

    Nulls sort last in ascending order and first in descending order, the way
    a database ``ORDER BY`` places them.
    """
    # Handle nulls consistently:
    # - In ASC order: nulls come last
    # - In DESC order: nulls come first
    # We use tuples where the first element determines null vs non-null precedence
    if value is None:
        if is_desc:
            # DESC: nulls should come first (smallest sort key)
            return (0,)
        # ASC: nulls should come last (largest sort key)
        return (2,)
    # Non-null values get precedence 1
    if is_desc:
        # For DESC order, negate numeric values or reverse string comparison
        if isinstance(value, (int, float)):
            return (1, -value)
        # For non-numeric values (strings, dates, etc.), use reverse comparison
        # We'll wrap in a special class that reverses all comparisons
        return (1, _ReverseCompare(value))
    # For ASC order, use value directly
    return (1, value)


def _compound_sort_key(
    item: dict[str, typing.Any], order_by: Sequence[str]
) -> tuple[typing.Any, ...]:
    """Create a compound sort key that matches database ORDER BY behavior"""
    key_parts: list[tuple[typing.Any, ...]] = []

    for o_key in order_by:
        is_desc = o_key.startswith("-")
        field_name = o_key[1:] if is_desc else o_key
        key_parts.append(_order_key_part(item.get(field_name), is_desc))

    return tuple(key_parts)


class DictDAO(DAOPort, RawQueryDAOPort, BoundedDeletePort, InsertIfAbsentPort):
    """A repository for storing data in a dictionary"""

    provider: "MemoryDatabase"

    def __init__(
        self,
        provider: "MemoryDatabase",
        entity_cls: type["BaseEntity"],
        database_model_cls: type[DatabaseModelPort],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = entity_cls.meta_.schema_name

    @override
    def __repr__(self) -> str:
        return f"DictDAO <{self.entity_cls.__name__}>"

    def _identifier(self, model_obj: dict[str, typing.Any]) -> typing.Any:
        """The identifier ``model_obj`` is stored under."""
        id_fld = id_field(self.entity_cls)
        assert id_fld is not None and id_fld.field_name is not None
        return model_obj[id_fld.field_name]

    def _set_auto_fields(
        self, session: MemorySession, model_obj: dict[str, typing.Any]
    ) -> dict[str, typing.Any]:
        """Set the values of the auto field using counter"""
        for field_name, field_obj in fields(self.entity_cls).items():
            is_auto_increment = getattr(field_obj, "increment", False)
            if is_auto_increment:
                counter_key = f"{self.schema_name}_{field_name}"
                if not (field_name in model_obj and model_obj[field_name] is not None):
                    # Increment the counter and it should start from 1
                    counter = next(session._db["counters"][counter_key])
                    if not counter:
                        counter = next(session._db["counters"][counter_key])

                    model_obj[field_name] = counter

        return model_obj

    def _storage_key(self, field_name: str) -> str:
        """Map an index field name to the key it is stored under.

        Records are keyed by attribute name (``attribute_name`` already folds
        in ``referenced_as``), while an :class:`~protean.core.index.Index`
        declares field names. For scalar fields the two coincide; this resolves
        the difference for value-object and association attributes.
        """
        field_obj = fields(self.entity_cls).get(field_name)
        # A field bound to an entity class always has ``attribute_name``
        # populated (via ``__set_name__``); guard for the unbound ``None`` case
        # by falling back to the passed-in name.
        if field_obj is not None and field_obj.attribute_name is not None:
            return field_obj.attribute_name
        # Already an attribute name (e.g. a value-object shadow attribute).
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

            # NULLs are distinct: skip enforcement when any indexed value is NULL.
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
        """The provider's committed rows of this schema that the session
        whose store is ``db`` neither wrote nor deleted."""
        # The session's own copy holds the rows it wrote or deleted, so the
        # committed view leaves those rows out.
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
        """Whether a committed row or a row in the session copy ``db`` holds
        a unique key of ``model_obj``.

        Reading the committed store also finds a row that another session
        committed after this session started. A row in the session's copy
        holds its key even when another session has since deleted it, because
        ``insert`` and ``update`` check the key against that same copy.
        """
        identifier = self._identifier(model_obj)
        return any(
            self._unique_index_collision(model_obj, records, identifier) is not None
            for records in (self._committed_rows(db), db["data"][self.schema_name])
        )

    def _drop_at_commit_if_key_taken(
        self, session: MemorySession, model_obj: dict[str, typing.Any]
    ) -> None:
        """Make ``session``'s commit drop the row written for ``model_obj``
        when another session commits a row with the same unique key first."""

        def staged_key_taken(
            record: dict[str, typing.Any], records: dict[typing.Any, typing.Any]
        ) -> bool:
            return self._unique_index_collision(record, records, None) is not None

        # Register under the identifier the write assigned, which an
        # ``Auto(increment=True)`` field only has after ``insert``. The commit
        # checks the record as last written, after any later write in this
        # session.
        session.write_if_absent(
            self.schema_name, self._identifier(model_obj), staged_key_taken
        )

    @override
    def insert_if_absent(self, session: SessionProtocol, model: typing.Any) -> bool:
        """Write ``model`` as a new row unless another row holds one of its
        unique keys.

        The check and the write run under the provider lock. The check reads
        both the committed store and this session's copy of it, as
        :meth:`_key_taken` states.

        Inside a Unit of Work the row is only staged. When another session
        commits a row with the same key before this one commits, the commit
        drops this row and keeps the other, and records the dropped row in the
        session's ``dropped_rows``.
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
        """Write ``model`` over its stored row unless another row holds one of
        its unique keys, with the checks :meth:`insert_if_absent` states."""
        memory_session = cast(MemorySession, session)
        with memory_session._db["lock"]:
            if self._key_taken(memory_session._db, model):
                return False
            self.update(session, model, expected_version=expected_version)
            self._drop_at_commit_if_key_taken(memory_session, model)
        return True

    @override
    def insert(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        """Write a record to the dict repository"""
        memory_session = cast(MemorySession, session)

        # Update the value of the counters
        model_obj = self._set_auto_fields(memory_session, model)

        # Add the entity to the repository
        identifier = self._identifier(model_obj)
        with memory_session._db["lock"]:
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
            # Trim database records over successive iterations
            #   Whatever is left at the end satisfy all criteria (AND)
            input_db = db
            for child in criteria.children:
                input_db = self._filter_child(child, input_db, child_negated)
            return input_db

        # Grow database records over successive iterations
        #   Whatever is left at the end satisfy any criteria (OR)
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
        """Read the repository and return results as per the filter.

        ``fields`` is accepted for interface parity. The in-memory store holds
        whole records in process, so there is no per-column fetch cost to save;
        the requested subset is selected when the caller builds ``Record``
        objects via ``to_records``. Records are returned whole here.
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

        # Sort the filtered results based on the order_by clause
        # Use compound sorting to match database behavior
        if order_by:
            items = sorted(items, key=lambda item: _compound_sort_key(item, order_by))

        # Apply offset always; when no limit is set, return the rest of the page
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
        """Update the entity record in the dictionary.

        When ``expected_version`` is set, the version check and write happen
        atomically under the database lock.
        """
        conn = cast(MemorySession, session)
        model_obj = model
        identifier = self._identifier(model_obj)
        with conn._db["lock"]:
            # Check if object is present
            if identifier not in conn._db["data"][self.schema_name]:
                raise ObjectNotFoundError(
                    f"`{self.__class__.__name__}` object with identifier {identifier} "
                    f"does not exist."
                )

            # Version check against this session's snapshot. This catches a
            # stale write early (the common sequential case, where the snapshot
            # already reflects a newer committed version). The authoritative
            # check for the *concurrent* case runs again against the live store
            # in ``MemorySession.commit`` — two writers that both pass here
            # against their own snapshots are reconciled there, so the stale one
            # still raises rather than silently losing its update.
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

            # Reject updates that would collide with another row on a declared
            # unique index, mirroring the relational adapters' DDL enforcement.
            self._check_unique_indexes(
                model_obj, conn._db["data"][self.schema_name], identifier
            )

            conn.write(self.schema_name, identifier, model_obj)

        return model_obj

    @override
    def update_all(
        self, session: SessionProtocol, criteria: Q, values: Mapping[str, typing.Any]
    ) -> int:
        """Update all objects satisfying the criteria"""
        conn = cast(MemorySession, session)

        items = self._filter_items(criteria, conn._db["data"][self.schema_name])

        update_count = 0
        for key in items:
            item = items[key]
            item.update(values)
            conn.write(self.schema_name, key, item)

            update_count += 1

        return update_count

    @override
    def claim_lock(self) -> RLock:
        """The provider's lock, held by the portable claim, the bounded delete
        and ``update_all``.

        The memory adapter has no row-level locking, and its ``update_all`` is
        not atomic across threads (it reads-then-writes). Holding the provider's
        lock across the whole read-and-claim section serializes concurrent
        claimers in-process, which is the strongest guarantee the single-process
        memory store can offer. Called outside a Unit of Work, ``DAO.update_all``
        holds the same lock from before its session copies the store until
        the session commits, so no claim commits between its match and its
        write. Inside a Unit of Work, the write commits with the Unit of Work,
        after the lock is released.

        The lock is a reentrant ``RLock``: a session's write is committed
        while the claim or ``update_all`` holds the lock, and
        :meth:`MemorySession.commit` re-acquires the same lock on this thread
        to run its compare-and-set, so it must nest without deadlocking.
        """
        return self.provider._locks[self.provider.name]

    @override
    def delete(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        """Delete the entity record in the dictionary"""
        conn = cast(MemorySession, session)
        model_obj = model
        identifier = self._identifier(model_obj)
        with conn._db["lock"]:
            # Check if object is present
            if identifier not in conn._db["data"][self.schema_name]:
                raise ObjectNotFoundError(
                    f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                    f"does not exist."
                )

            conn.delete(self.schema_name, identifier)

        return model_obj

    @override
    def count(self, session: SessionProtocol, criteria: Q) -> int:
        """Count items matching ``criteria`` without materializing entities."""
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
        """Bounded delete for the in-memory adapter.

        Holds the provider lock across the match-and-delete so a concurrent
        writer cannot remove or insert rows between selecting the batch and
        deleting it, the same guarantee :meth:`claim_lock` gives a claim.
        """
        conn = cast(MemorySession, session)

        with conn._db["lock"]:
            records = conn._db["data"].get(self.schema_name, {})
            # No copy when there is no criteria: we only read keys/values here
            # and delete from the live store below, all under the lock.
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
        """Delete the dictionary object by its criteria"""
        conn = cast(MemorySession, session)
        items: dict[typing.Any, typing.Any] | list[typing.Any] = []

        if criteria:
            # Delete the object from the dictionary and return the deletion count
            items = self._filter_items(criteria, conn._db["data"][self.schema_name])

            # Delete all the matching identifiers
            with conn._db["lock"]:
                for identifier in items:
                    conn.delete(self.schema_name, identifier)
        else:
            # Delete every record one at a time (rather than dropping the whole
            # schema) so the commit merge removes exactly what this session saw
            # and does not clobber records another session inserted concurrently.
            with conn._db["lock"]:
                items = list(conn._db["data"].get(self.schema_name, {}))
                for identifier in items:
                    conn.delete(self.schema_name, identifier)

        return len(items)

    @override
    def raw(
        self, session: SessionProtocol, query: typing.Any, data: typing.Any = None
    ) -> ResultSet:
        """Run raw query on Repository.

        For this stand-in repository, the query string is a json string that contains kwargs
        criteria with straight-forward equality checks. Individual criteria are always AND-ed
        and the result is always a subset of the full repository.

        We will ignore the `data` parameter for this kind of repository.
        """
        items = self.provider.raw(query, data)
        return ResultSet(offset=1, limit=len(items), total=len(items), items=items)

    @override
    def has_table(self) -> bool:
        """Always returns True for MemoryDatabase as it is always available"""
        return True


class MemoryLookup(LookupPort):
    """Base class for Memory provider lookups.

    Subclasses implement ``evaluate()`` which returns a boolean result
    by comparing ``self.source`` (stored value) against ``self.target``
    (filter value) directly — no string construction or eval().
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
        """Evaluate the lookup comparison. Override in subclasses."""
        raise NotImplementedError


@MemoryDatabase.register_lookup
class Exact(MemoryLookup):
    """Exact Match Query"""

    lookup_name = "exact"

    @override
    def evaluate(self) -> bool:
        return self._matches(self.source, self.target)


@MemoryDatabase.register_lookup
class IExact(MemoryLookup):
    """Case-Insensitive Exact Match Query"""

    lookup_name = "iexact"

    @override
    def evaluate(self) -> bool:
        return str(self.source).lower() == str(self.target).lower()


@MemoryDatabase.register_lookup
class Contains(MemoryLookup):
    """Contains Query"""

    lookup_name = "contains"

    @override
    def evaluate(self) -> bool:
        return self._coerce(self.target) in self._coerce(self.source)


@MemoryDatabase.register_lookup
class IContains(MemoryLookup):
    """Case-Insensitive Contains Query"""

    lookup_name = "icontains"

    @override
    def evaluate(self) -> bool:
        return str(self.target).lower() in str(self.source).lower()


@MemoryDatabase.register_lookup
class Startswith(MemoryLookup):
    """Startswith Query"""

    lookup_name = "startswith"

    @override
    def evaluate(self) -> bool:
        return str(self._coerce(self.source)).startswith(str(self._coerce(self.target)))


@MemoryDatabase.register_lookup
class Endswith(MemoryLookup):
    """Endswith Query"""

    lookup_name = "endswith"

    @override
    def evaluate(self) -> bool:
        return str(self._coerce(self.source)).endswith(str(self._coerce(self.target)))


@MemoryDatabase.register_lookup
class GreaterThan(MemoryLookup):
    """Greater than Query"""

    lookup_name = "gt"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source > target)


@MemoryDatabase.register_lookup
class GreaterThanOrEqual(MemoryLookup):
    """Greater than or Equal Query"""

    lookup_name = "gte"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source >= target)


@MemoryDatabase.register_lookup
class LessThan(MemoryLookup):
    """Less than Query"""

    lookup_name = "lt"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source < target)


@MemoryDatabase.register_lookup
class LessThanOrEqual(MemoryLookup):
    """Less than or Equal Query"""

    lookup_name = "lte"

    @override
    def evaluate(self) -> bool:
        source, target = self._coerce_pair(self.source, self.target)
        return bool(source <= target)


@MemoryDatabase.register_lookup
class In(MemoryLookup):
    """In Query"""

    lookup_name = "in"

    @override
    def evaluate(self) -> bool:
        target = (
            self.target if isinstance(self.target, (list, tuple)) else [self.target]
        )
        return any(self._matches(self.source, t) for t in target)


@MemoryDatabase.register_lookup
class Any(MemoryLookup):
    """Any Query for Lists"""

    lookup_name = "any"

    @override
    def evaluate(self) -> bool:
        source = (
            self.source if isinstance(self.source, (list, tuple)) else [self.source]
        )
        target = (
            self.target if isinstance(self.target, (list, tuple)) else [self.target]
        )
        # Pairwise equality, not a set: list elements such as dicts (from
        # ``List(content_type=dict)`` or serialized value objects) are not
        # hashable, so membership must use equality, not hashing.
        return any(self._matches(x, t) for x in source for t in target)


@MemoryDatabase.register_lookup
class Overlap(Any):
    """Array overlap query.

    Matches when the source list shares at least one element with the target
    list. For the in-memory store this is the same equality-based membership
    test as :class:`Any` (which compares elements by equality, not hashing, so
    unhashable items such as dicts are supported); the distinct name keeps
    parity with the SQLAlchemy adapter, where ``overlap`` maps to the native
    array ``&&`` operator.
    """

    lookup_name = "overlap"


@MemoryDatabase.register_lookup
class IsNull(MemoryLookup):
    """IS NULL / IS NOT NULL Query.

    ``Q(field__isnull=True)`` matches rows where ``field`` is ``None``;
    ``Q(field__isnull=False)`` matches rows where ``field`` is not ``None``.
    """

    lookup_name = "isnull"
    null_safe = True

    @override
    def evaluate(self) -> bool:
        return self.source is None if self.target else self.source is not None


def register() -> None:
    """Register MemoryDatabase with Protean.

    MemoryDatabase is always available as it has no external dependencies.
    """
    databases.register("memory", "protean.adapters.database.memory.MemoryDatabase")


_PORT_CHECK: type[DatabasePort] = MemoryDatabase
_MODEL_PORT_CHECK: type[DatabaseModelPort] = MemoryModel
_DAO_PORT_CHECK: type[DAOPort] = DictDAO

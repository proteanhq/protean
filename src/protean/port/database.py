"""The ports a database adapter implements."""

import logging
import pathlib
from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Flag, auto
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, runtime_checkable

from protean.exceptions import ConfigurationError
from protean.port.health import PoolStats
from protean.utils import DomainObjects

__all__ = [
    "DatabaseCapabilities",
    "DatabaseHealth",
    "DatabaseModelPort",
    "DatabasePort",
    "RawQueryDatabasePort",
    "SchemaMigrationDatabasePort",
    "SchemaMigrator",
    "SessionProtocol",
]

if TYPE_CHECKING:
    from sqlalchemy import MetaData

    from protean.core.database_model import BaseDatabaseModel
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.core.queryset import Record
    from protean.domain import Domain
    from protean.port.dao import DAOPort, LookupPort

logger = logging.getLogger(__name__)


class DatabaseCapabilities(Flag):
    """The behaviours a database provider supports.

    Each provider declares one value through `DatabasePort.capabilities`. The
    value is most often a named set, such as `RELATIONAL`. The flags are
    independent, so a provider can declare any combination of them.
    """

    CRUD = auto()
    """Writes, reads and deletes of single records."""

    FILTER = auto()
    """Queries that filter records by lookup criteria."""

    BULK_OPERATIONS = auto()
    """`update_all` and `delete_all`."""

    ORDERING = auto()
    """Sorting in the store, such as SQL `ORDER BY`."""

    TRANSACTIONS = auto()
    """Atomic commit and rollback in the store."""

    SIMULATED_TRANSACTIONS = auto()
    """Commit and rollback inside the process, with no durability."""

    OPTIMISTIC_LOCKING = auto()
    """Version-checked writes, as `DAOPort.update` describes them."""

    RAW_QUERIES = auto()
    """Queries in the store's native language, through `RawQueryDatabasePort`."""

    SCHEMA_MANAGEMENT = auto()
    """Creating and dropping the tables or indices of the domain's elements."""

    CONNECTION_POOLING = auto()
    """A pool of reused connections."""

    SCHEMA_MIGRATIONS = auto()
    """Versioned schema changes through a `SchemaMigrator`."""

    NATIVE_JSON = auto()
    """JSON columns in the store."""

    NATIVE_ARRAY = auto()
    """Array columns in the store."""

    NATIVE_CLAIM = auto()
    """Claims of rows in one statement, through `NativeClaimPort`."""

    BOUNDED_DELETE = auto()
    """Deletes of up to ``limit`` rows in one operation, with no separate read of
    their ids."""

    FILTERED_CLAIM_CANDIDATES = auto()
    """Claim candidate pages that leave held rows out."""

    INSERT_IF_ABSENT = auto()
    """Writes of a row only when no other row holds its unique key, in one
    atomic step."""

    BASIC_STORAGE = CRUD | FILTER | BULK_OPERATIONS | ORDERING
    """The set every provider supports."""

    RELATIONAL = (
        BASIC_STORAGE
        | TRANSACTIONS
        | OPTIMISTIC_LOCKING
        | RAW_QUERIES
        | SCHEMA_MANAGEMENT
        | CONNECTION_POOLING
    )

    DOCUMENT_STORE = BASIC_STORAGE | SCHEMA_MANAGEMENT | OPTIMISTIC_LOCKING

    IN_MEMORY = (
        BASIC_STORAGE | SIMULATED_TRANSACTIONS | OPTIMISTIC_LOCKING | RAW_QUERIES
    )


@runtime_checkable
class SessionProtocol(Protocol):
    """The session that ``DatabasePort.get_session`` and ``new_session`` return.

    The adapter of a store without transactions, such as Elasticsearch, makes
    each session method a no-op. Its session's constructor sets ``is_active``
    to ``True``.
    """

    @property
    def is_active(self) -> bool:
        """Whether the session can run operations without a rollback first."""
        ...

    def commit(self) -> None:
        """Commit the session's transaction."""
        ...

    def rollback(self) -> None:
        """Roll back the session's transaction."""
        ...

    def close(self) -> None:
        """End the session and release its resources."""
        ...


@runtime_checkable
class SchemaMigrator(Protocol):
    """The migrator that ``Database.schema_migrator`` returns.

    A schema migrator keeps a versioned history of one provider's schema in a
    folder on disk. The ``protean db`` migration commands call the migrator. The
    commands never import the migration tool that the migrator wraps.
    """

    def init(self, domain_path: str) -> None:
        """Create the migrations folder for ``domain_path``.

        Raises:
            ConfigurationError: The folder exists and is not empty. The folder
                stays unchanged.
        """

    def migrate(self, message: str) -> pathlib.Path | None:
        """Write a migration from the change between the model and the database.

        Returns:
            The path of the written migration file, or ``None`` when the model
            and the database do not differ. No file is written in that case.

        Raises:
            ConfigurationError: The migration tool reports an error.
        """

    def upgrade(self, revision: str = "head", sql: bool = False) -> None:
        """Apply migrations up to ``revision``.

        With ``sql``, print the SQL instead and do not connect to the database.

        Raises:
            ConfigurationError: The migration tool reports an error.
        """

    def downgrade(self, revision: str, sql: bool = False) -> None:
        """Revert migrations down to ``revision``.

        With ``sql``, print the SQL instead and do not connect to the database.

        Raises:
            ConfigurationError: The migration tool reports an error.
        """

    def check(self) -> list[str]:
        """Compare the database with the provider's table definitions.

        Writes nothing to the database.

        Returns:
            A list with one line per difference, such as
            ``add_column order.discount``. Each line has the form
            ``<operation> <table>[.<column or index>]``. The list is empty when
            the database and the table definitions agree.

        Raises:
            ConfigurationError: The database is not at the latest migration,
                cannot be read, or the migration tool reports an error.
        """


@dataclass(frozen=True)
class DatabaseHealth:
    """What `DatabasePort.health` reports."""

    pool: PoolStats | None
    """The provider's connection pool, or `None` for a provider without one or
    whose pool keeps no counters."""


class DatabaseModelPort(Protocol):
    """The class methods the framework calls on an adapter's database model.

    A DAO converts an entity to a record with `from_entity` on each
    single-entity write, and a query converts records back with `to_entity` or
    `to_records`. Protean calls each member on the model class.

    `BaseDatabaseModel`, the class a user subclasses with
    `@domain.database_model`, satisfies this Protocol structurally.
    """

    @classmethod
    @abstractmethod
    def from_entity(cls, entity: "BaseEntity | BaseProjection") -> Any:
        """Return the storage record for `entity`, ready for the adapter to persist."""

    @classmethod
    @abstractmethod
    def to_entity(cls, item: Any) -> "BaseEntity | BaseProjection":
        """Build the entity, aggregate or projection in the storage record `item`."""

    @classmethod
    @abstractmethod
    def to_records(cls, items: list[Any], fields: list[str]) -> "list[Record]":
        """Return one read-only `Record` per storage record in `items`, in order.

        Each `Record` holds only the attributes `fields` names, keyed by these
        domain names, such as `status` or `ship__city`.
        """

    @classmethod
    @abstractmethod
    def stored_names(cls) -> dict[str, str]:
        """Return the stored name of each attribute the model stores, keyed by domain name.

        A field is keyed by its name, a `Reference` link by
        `<field>_<linked attribute>`, such as `order_id`, and a value object's
        attribute by `<field>__<attribute>`. A link keeps that key when `via` on
        the parent's field names it otherwise. The link of a parent's annotated
        field with no `via` is keyed `<parent>_id`, whatever the parent's
        identifier is called. A `Reference` that holds more than one link keys
        each by the link's own name. A `via` link that Protean adds to the child
        is keyed by its own name when the child has another field, or stores
        another attribute, under the default name. A `via` link that the child
        declares as a field is keyed by that field's name. `_version` has no
        entry.
        """


class DatabasePort(Protocol):
    """The members every database provider implements.

    A provider holds one database's connection settings. It returns sessions
    and DAOs, builds the database model for each entity, and creates and drops
    the tables or indices the domain's elements need. An adapter subclasses
    this protocol explicitly, or the sub-protocol of each capability flag it
    declares: `RawQueryDatabasePort` or `SchemaMigrationDatabasePort`.
    """

    database_type: ClassVar[str]
    """A short identifier for the database, such as `"memory"`,
    `"elasticsearch"` or one of the SQLAlchemy dialect names."""

    database_model_class: ClassVar[type["BaseDatabaseModel"]]
    """The base class of the provider's database models. It reads the rename
    form of a declared database model with no connection."""

    name: str
    domain: "Domain"
    config: Mapping[str, Any]

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, Any]
    ) -> None: ...

    @property
    @abstractmethod
    def capabilities(self) -> DatabaseCapabilities:
        """The behaviours this provider supports."""

    @abstractmethod
    def get_session(self) -> SessionProtocol:
        """Return the session a Unit of Work commits or rolls back.

        The session's transaction is open and ready to use. For a backend without
        transactions, the session's methods do nothing and its `is_active` is
        `True`.
        """

    @abstractmethod
    def new_session(self) -> SessionProtocol:
        """Return a new session, independent of any session a Unit of Work holds.

        The `DAO` service runs a standalone operation in it, and ends it with
        `commit` or `rollback` and then `close`.
        """

    @abstractmethod
    def commit(self, session: SessionProtocol) -> None:
        """Commit `session`.

        Raises:
            ExpectedVersionError: A version-checked write in the session found
                a newer stored version.
        """

    @abstractmethod
    def rollback(self, session: SessionProtocol) -> None:
        """Roll back `session`."""

    def flush(self, session: SessionProtocol) -> None:
        """Run `session`'s pending writes inside its transaction, without committing.

        Does nothing by default, for a session that writes at commit.

        Raises:
            ExpectedVersionError: A version-checked write in the session found
                a newer stored version.
        """
        # Mypy treats a Protocol member with a docstring-only body as abstract.
        # Without this return, every provider would have to implement `flush`.
        return None  # noqa: RET501

    def flush_early(self, session: SessionProtocol) -> None:
        """Run `session`'s pending writes for `DAO.flush()`, without committing.

        A save that writes an aggregate with child entities calls `DAO.flush()`.
        Calls `flush` by default.

        Override it when the adapter's `flush` holds a lock of the adapter's own
        until the session commits. The override flushes and takes no hold that
        lasts past its return. Without the override, two Units of Work that
        flush two databases early, in opposite orders, can deadlock. An adapter
        that wraps another adapter forwards both members.

        Raises:
            ExpectedVersionError: A version-checked write in the session found
                a newer stored version.
        """
        self.flush(session)

    @abstractmethod
    def get_connection(self) -> object:
        """Return the adapter's native handle.

        For example, a SQLAlchemy session or an Elasticsearch client.
        """

    @abstractmethod
    def ping(self) -> bool:
        """Return whether the database is reachable."""

    @abstractmethod
    def health(self) -> DatabaseHealth:
        """Return the provider's health record."""

    def close(self) -> None:
        """Release the provider's connections and pools. Does nothing by default."""
        # Mypy treats a Protocol member with a docstring-only body as abstract.
        # Without this return, every provider would have to implement `close`.
        return None  # noqa: RET501

    @abstractmethod
    def clear(self) -> None:
        """Remove every record from the provider's store."""

    def create_schema(self) -> None:
        """Create the missing tables or indices that the domain's elements need.

        Does nothing by default.
        """
        # Mypy treats a Protocol member with a docstring-only body as abstract.
        # Without this return, every provider would have to implement
        # `create_schema`.
        return None  # noqa: RET501

    def drop_schema(self) -> None:
        """Drop the tables or indices the domain's elements own.

        Does nothing by default.
        """
        # Mypy treats a Protocol member with a docstring-only body as abstract.
        # Without this return, every provider would have to implement
        # `drop_schema`.
        return None  # noqa: RET501

    @abstractmethod
    def dao_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: "type[DatabaseModelPort]",
    ) -> "DAOPort":
        """Return the adapter DAO that stores `entity_cls` through `model_cls`."""

    @abstractmethod
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: "type[BaseDatabaseModel] | None" = None,
    ) -> "type[DatabaseModelPort]":
        """Return the database model class for `entity_cls`.

        When `model_cls` is a user-defined model, it returns a subclass of that
        model with the adapter's internals added. It returns `model_cls`
        unchanged when `model_cls` already subclasses the adapter's model class.
        Without `model_cls`, it builds a model from the entity's fields. The
        adapter caches each class it builds or decorates per entity, and later
        calls for that entity return the cached class.
        """

    @classmethod
    @abstractmethod
    def get_lookups(cls) -> "Mapping[str, type[LookupPort]]":
        """Return the provider class's lookup classes, keyed by lookup name."""

    @abstractmethod
    def get_lookup(self, lookup_name: str) -> "type[LookupPort]":
        """Return the lookup class registered under `lookup_name`.

        Raises:
            NotImplementedError: No lookup is registered under `lookup_name`.
                The message names the lookup and the provider.
        """


class RawQueryDatabasePort(DatabasePort, Protocol):
    """The protocol of a provider that runs raw queries.

    A provider that declares `DatabaseCapabilities.RAW_QUERIES` subclasses this
    protocol and implements `raw`.
    """

    @abstractmethod
    def raw(self, query: Any, data: Any = None) -> Any:
        """Run `query` on the provider's connection and return the result unchanged."""


class SchemaMigrationDatabasePort(DatabasePort, Protocol):
    """The protocol of a provider that keeps a versioned schema history.

    A provider that declares `DatabaseCapabilities.SCHEMA_MIGRATIONS`
    subclasses this protocol and implements its members.
    """

    @property
    @abstractmethod
    def metadata(self) -> "MetaData":
        """The SQLAlchemy `MetaData` holding every table the provider owns."""

    @abstractmethod
    def schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
        """Return the schema migrator that keeps its history in `directory`."""


def element_database(element_cls: type[Any]) -> str | None:
    """Return the name of the database that persists ``element_cls``.

    An entity uses its aggregate's database. It returns ``None`` when
    ``element_cls`` names no database, such as a cache-backed projection, an
    abstract entity, or an event.

    Raises:
        ConfigurationError: The ``part_of`` chain of an entity loops back on
            itself, or reaches a string that ``domain.init()`` has not resolved
            to a class yet.
    """
    # ``domain.init()`` copies the aggregate's ``database`` onto each concrete
    # entity, so an entity looked up before ``init()`` reads it from its
    # aggregate.
    owner: Any = element_cls
    seen: set[type[Any]] = set()
    while not hasattr(owner.meta_, "database"):
        if getattr(owner, "element_type", None) != DomainObjects.ENTITY:
            return None
        if owner in seen:
            raise ConfigurationError(
                f"The `part_of` chain of `{element_cls.__name__}` loops back "
                "on itself; an entity chain must end at an aggregate"
            )
        seen.add(owner)
        owner = getattr(owner.meta_, "part_of", None)
        if isinstance(owner, str):
            raise ConfigurationError(
                f"`{element_cls.__name__}` takes its database from `{owner}`, "
                "which is not resolved to a class yet; call `domain.init()` first"
            )
        if not isinstance(owner, type):
            return None
    database: str | None = owner.meta_.database
    return database

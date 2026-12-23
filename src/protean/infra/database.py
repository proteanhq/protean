"""The `Database` service and the `Databases` container.

A database adapter stores a domain's aggregates, entities and projections.
`Database` wraps one adapter, and `Databases` holds the domain's databases and
the repositories they serve.
"""

import collections.abc
import logging
import pathlib
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from importlib import metadata
from typing import TYPE_CHECKING, Any, Protocol, cast, override, runtime_checkable

from protean.core.repository import BaseRepository, repository_factory
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.infra.registry import databases as database_registry
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SchemaMigrationDatabasePort,
    SchemaMigrator,
    SessionProtocol,
    element_database,
)
from protean.utils import DomainObjects, _fully_qualified_name
from protean.utils.class_form import FRAMEWORK_BUILT

if TYPE_CHECKING:
    from sqlalchemy import MetaData

    from protean.core.database_model import BaseDatabaseModel
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain
    from protean.port.dao import DAOPort, LookupPort
    from protean.utils.container import OptionsMixin

logger = logging.getLogger(__name__)

# The sub-protocol an adapter subclasses for each flag that needs extra members.
_CAPABILITY_PORTS: dict[DatabaseCapabilities, type[object]] = {
    DatabaseCapabilities.RAW_QUERIES: RawQueryDatabasePort,
    DatabaseCapabilities.SCHEMA_MIGRATIONS: SchemaMigrationDatabasePort,
}


@runtime_checkable
class _FlushesWithoutHold(Protocol):
    """An adapter whose flush holds a lock until commit, with a check that holds none.

    The check looks the method up on the adapter's class. An adapter that wraps
    another and forwards calls through ``__getattr__`` matches only when it
    defines ``_flush_without_hold`` itself.
    """

    def _flush_without_hold(self, session: SessionProtocol) -> None:
        """Run the flush checks on ``session`` and take no hold of the lock."""
        ...  # pragma: no cover


def owns(domain: "Domain", provider_name: str, element_cls: type[Any]) -> bool:
    """Return whether the database ``provider_name`` holds a table or index for ``element_cls``.

    It returns ``False`` for:

    - **Event-sourced aggregates**: They persist to the event store.
    - **Entities of event-sourced aggregates** (at any nesting depth): They
      follow their root aggregate into the event store.
    - **Cache-backed elements**, such as ``@domain.projection(cache=...)``:
      They persist to a cache adapter and carry ``meta_.database is None``.
    - **Elements owned by a different database**: In a domain with several
      databases, each database materializes only the elements configured to it.

    ``domain.databases`` holds no database before ``domain.init()``, so the
    database match raises ``ConfigurationError`` before init. The event-sourced
    check for an entity also needs ``domain.init()``, which sets
    ``meta_.aggregate_cluster``.

    Raises:
        ConfigurationError: ``element_cls`` names a database that is not
            configured, or ``element_database`` refuses its ``part_of`` chain.
    """
    meta = element_cls.meta_

    # An entity's ``aggregate_cluster`` is its root aggregate, and an
    # aggregate is its own cluster. A projection has no cluster, so the
    # element stands in for one.
    cluster = getattr(meta, "aggregate_cluster", None) or element_cls
    if getattr(cluster.meta_, "is_event_sourced", False):
        return False

    database_name = element_database(element_cls)
    if database_name is None:
        return False

    # An unknown database name is a misconfiguration. Raising here keeps the
    # element from being skipped without notice.
    if database_name not in domain.databases:
        raise ConfigurationError(
            f"{element_cls.__name__} references provider '{database_name}', "
            f"but no provider is configured with that name"
        )

    # Database names are the unique keys of the container, so equal names
    # mean the same database.
    return database_name == provider_name


class Database:
    """Service that stores a domain's elements in one database adapter.

    `domain.databases[<name>]` returns one. The adapter stays internal, so
    application code reads the database's settings through `config` and the
    native handle through `get_connection()`.

    Raises:
        ConfigurationError: The adapter declares `RAW_QUERIES` without
            subclassing `RawQueryDatabasePort`, or `SCHEMA_MIGRATIONS` without
            subclassing `SchemaMigrationDatabasePort`.
    """

    def __init__(self, domain: "Domain", name: str, adapter: DatabasePort) -> None:
        self.domain = domain
        self.name = name
        self._adapter = adapter
        self._check_capability_ports()
        # Whether the framework creates, clears and drops the database's tables.
        self._managed: bool = adapter.config.get("managed", True)

    def _check_capability_ports(self) -> None:
        adapter_cls = type(self._adapter)
        for flag, port in _CAPABILITY_PORTS.items():
            if flag in self._adapter.capabilities and port not in adapter_cls.__mro__:
                raise ConfigurationError(
                    f"Provider '{self.name}' declares DatabaseCapabilities."
                    f"{flag.name}, but {adapter_cls.__name__} does not subclass "
                    f"{port.__name__}."
                )

    def _require(self, flag: DatabaseCapabilities, feature: str) -> None:
        if flag not in self.capabilities:
            raise NotSupportedError(
                f"Provider '{self.name}' ({type(self._adapter).__name__}) "
                f"does not support {feature}"
            )

    @property
    def config(self) -> Mapping[str, Any]:
        """The database's settings from the domain config."""
        return self._adapter.config

    @property
    def capabilities(self) -> DatabaseCapabilities:
        """The behaviours the adapter supports."""
        return self._adapter.capabilities

    def raw(self, query: Any, data: Any = None) -> Any:
        """Run ``query`` in the store's native language and return the result unchanged.

        Raises:
            NotSupportedError: The adapter does not declare ``RAW_QUERIES``.
        """
        self._require(DatabaseCapabilities.RAW_QUERIES, "raw queries")
        return cast(RawQueryDatabasePort, self._adapter).raw(query, data)

    def ping(self) -> bool:
        """Return whether the database is reachable."""
        return self._adapter.ping()

    def health(self) -> DatabaseHealth:
        """Return the database's health record."""
        return self._adapter.health()

    def get_connection(self) -> object:
        """Return the adapter's native handle, such as a SQLAlchemy session."""
        return self._adapter.get_connection()

    def clear(self) -> None:
        """Remove every record of the domain's elements from the database.

        A SQL database keeps the rows of a SQL event store that shares it.
        """
        self._adapter.clear()

    @property
    def metadata(self) -> "MetaData":
        """The SQLAlchemy ``MetaData`` holding every table this database owns.

        Raises:
            NotSupportedError: The adapter does not declare ``SCHEMA_MIGRATIONS``.
        """
        self._require(DatabaseCapabilities.SCHEMA_MIGRATIONS, "schema metadata")
        return cast(SchemaMigrationDatabasePort, self._adapter).metadata

    def schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
        """Return the schema migrator that keeps its history in ``directory``.

        Raises:
            NotSupportedError: The adapter does not declare ``SCHEMA_MIGRATIONS``.
        """
        self._require(DatabaseCapabilities.SCHEMA_MIGRATIONS, "schema migrations")
        return cast(SchemaMigrationDatabasePort, self._adapter).schema_migrator(
            directory
        )

    def _owns(self, element_cls: type[Any]) -> bool:
        return owns(self.domain, self.name, element_cls)

    @property
    def _database_type(self) -> str:
        return self._adapter.database_type

    def _get_session(self) -> SessionProtocol:
        return self._adapter.get_session()

    def _new_session(self) -> SessionProtocol:
        return self._adapter.new_session()

    def _flush(self, session: SessionProtocol) -> None:
        self._adapter.flush(session)

    def _flush_early(self, session: SessionProtocol) -> None:
        """Flush ``session`` before the session commits.

        On an adapter with a flush check that takes no hold, such as the memory
        adapter, the flush takes no hold of the provider lock. Other adapters
        run their ``flush``.
        """
        # A lock held until commit would let two Units of Work that flush two
        # memory providers early, in opposite orders, deadlock.
        if isinstance(self._adapter, _FlushesWithoutHold):
            self._adapter._flush_without_hold(session)
        else:
            self._adapter.flush(session)

    def _commit(self, session: SessionProtocol) -> None:
        self._adapter.commit(session)

    def _rollback(self, session: SessionProtocol) -> None:
        self._adapter.rollback(session)

    def _create_schema(self) -> None:
        self._adapter.create_schema()

    def _drop_schema(self) -> None:
        self._adapter.drop_schema()

    def _close(self) -> None:
        self._adapter.close()

    def _get_lookup(self, lookup_name: str) -> "type[LookupPort]":
        return self._adapter.get_lookup(lookup_name)

    def _dao_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[DatabaseModelPort],
    ) -> "DAOPort":
        return self._adapter.dao_for(entity_cls, model_cls)

    def _model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: "type[BaseDatabaseModel] | None" = None,
    ) -> type[DatabaseModelPort]:
        return self._adapter.model_for(entity_cls, model_cls)


def _without_password(uri: Any) -> str:
    """Return ``uri`` with any password replaced by ``***``, safe to show.

    The query string and fragment are left out, because a driver can read
    credentials from them. A URI that is not a string, such as
    Elasticsearch's dict of hosts, is replaced as a whole, because its
    credentials can sit anywhere in it.
    """
    if not isinstance(uri, str):
        return "<not shown>"
    scheme, separator, rest = uri.partition("://")
    if not separator:
        return "<not shown>"
    # A password can hold "/", "?" or "#", so the userinfo is read before
    # the query is cut. The username holds none of ":", "/" or "@", so an
    # "@" inside the query, as in "?password=a@b", is not read as userinfo.
    # The password runs to its first "@", then on to each later "@" that no
    # "/", "?" or "#" comes before, so an "@" in the password is kept out of
    # the host and an "@" in the path or query is kept out of the password.
    userinfo = re.match(r"([^:/@]*)(:[^@]*(?:@[^@/?#]*)*)?@", rest)
    location = rest[userinfo.end() :] if userinfo else rest
    location = re.split(r"[?#]", location, maxsplit=1)[0]
    if not userinfo:
        return f"{scheme}://{location}"
    username, password = userinfo.groups()
    return f"{scheme}://{username}{':***' if password is not None else ''}@{location}"


def _known_database_types() -> set[str]:
    """Return the database types a repository or database model may name.

    The set holds the ``database_type`` of every adapter in the databases
    registry. Two kinds of adapter count under their name instead, because
    their ``database_type`` cannot be read: a registered adapter that fails to
    load or to pass the registry's checks, and an entry point in the
    ``protean.databases`` group that registered nothing, as the built-in
    SQLAlchemy and Elasticsearch adapters do when their extra is not
    installed. Each built-in adapter's name equals its ``database_type``.
    """
    # ``list()`` does not load entry points, and this check can run before
    # any ``get()`` has loaded them.
    database_registry._discover_plugins()
    registered = database_registry.list()
    known = {
        entry_point.name
        for entry_point in metadata.entry_points().select(group=database_registry.group)
        if entry_point.name not in registered
    }
    for name in registered:
        try:
            database_type = database_registry.get(name).database_type
        except Exception:  # noqa: BLE001 - an adapter is third-party code
            database_type = None
        known.add(database_type if isinstance(database_type, str) else name)
    return known


def _adapter_model_class(database_type: str) -> type["BaseDatabaseModel"]:
    """Return the ``database_model_class`` of the adapter for ``database_type``.

    The adapter registered under the name ``database_type`` is tried first.
    The lookup loads adapter classes and opens no connection.

    Raises:
        ConfigurationError: No registered adapter of that type loads. The
            message holds the load error of the adapter registered under the
            name ``database_type``.
    """
    database_registry._discover_plugins()
    names = sorted(database_registry.list(), key=lambda name: name != database_type)
    load_error = None
    for name in names:
        try:
            provider_cls = database_registry.get(name)
        except Exception as exc:  # noqa: BLE001 - an adapter is third-party code
            if name == database_type:
                load_error = exc
            continue
        if provider_cls.database_type == database_type:
            return provider_cls.database_model_class
    if load_error is not None:
        raise ConfigurationError(str(load_error)) from load_error
    raise ConfigurationError(
        f"No registered database adapter provides database_type `{database_type}`."
    )


def _adapter_model_classes() -> list[type["BaseDatabaseModel"]]:
    """Return the ``database_model_class`` of every registered adapter that loads, each once.

    An adapter that fails to load or to pass the registry's checks is skipped.
    """
    database_registry._discover_plugins()
    model_classes: list[type[BaseDatabaseModel]] = []
    for name in database_registry.list():
        try:
            model_cls = database_registry.get(name).database_model_class
        except Exception as exc:  # noqa: BLE001 - an adapter is third-party code
            logger.debug(f"Skipping database adapter '{name}': {exc}")
            continue
        if model_cls not in model_classes:
            model_classes.append(model_cls)
    return model_classes


def _wildcard_database_type(element_cls: type[Any]) -> str | None:
    """Return the ``database_type`` that makes ``element_cls`` serve every database."""
    return "ALL" if element_cls.element_type == DomainObjects.REPOSITORY else None


def _accepted_database_types(element_cls: type[Any], known: set[str]) -> str:
    """Return the sentence that lists the values ``element_cls`` may declare."""
    types = ", ".join(sorted(known)) or "none, because no adapter is registered"
    if element_cls.element_type == DomainObjects.REPOSITORY:
        return f"Use `ALL` or one of: {types}"
    return f"Leave it unset or use one of: {types}"


def _close_quietly(name: str, adapter: DatabasePort) -> None:
    try:
        adapter.close()
    # Cleanup on the way to re-raising an error: a failure here is logged and
    # must not replace that error.
    except Exception:
        logger.exception("Error closing provider '%s'", name)


class Databases(collections.abc.MutableMapping[str, Database]):
    """The domain's `Database` services, keyed by provider name."""

    def __init__(self, domain: "Domain") -> None:
        self.domain = domain
        self._databases: dict[str, Database] | None = None
        # False after ``_initialize(connect=False)``. An adapter built after
        # the providers reads it to skip its own connection checks.
        self._connect = True

        # Repositories are cached here after the first lookup. The outer key is
        # the aggregate's fully qualified name, such as 'app.User'. The inner
        # key is a database type, such as 'postgresql', or 'ALL' for a
        # repository that serves every database.
        self._repositories: dict[str, dict[str, type[BaseRepository]]] = defaultdict(
            dict
        )

    @override
    def __getitem__(self, key: str) -> Database:
        if not self._databases:
            raise KeyError(key)
        return self._databases[key]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self._databases) if self._databases else iter({})

    @override
    def __len__(self) -> int:
        return len(self._databases) if self._databases else 0

    @override
    def __setitem__(self, key: str, value: Database) -> None:
        """Store `value` under `key`.

        Raises:
            TypeError: `value` is not a `Database`, such as a bare adapter.
        """
        if not isinstance(value, Database):
            raise TypeError(
                f"Database provider '{key}' must be a Database, "
                f"got {type(value).__name__}"
            )
        if self._databases is None:
            self._databases = {}

        self._databases[key] = value

    @override
    def __delitem__(self, key: str) -> None:
        if not self._databases:
            raise KeyError(key)
        del self._databases[key]

    def _construct_repository(
        self, part_of: type["OptionsMixin"]
    ) -> type[BaseRepository]:
        repository_cls = type(
            part_of.__name__ + "Repository", (BaseRepository,), {FRAMEWORK_BUILT: True}
        )
        repository_cls = repository_factory(
            repository_cls, self.domain, part_of=part_of, _auto_constructed=True
        )
        return repository_cls

    def _register_repository(
        self, part_of: type["OptionsMixin"], repository_cls: type[BaseRepository]
    ) -> None:
        # An explicit ``database_type`` locks the repository to that database
        # type. A repository registered with
        # ``@domain.repository(part_of=Post, database_type="postgresql")``
        # serves only a PostgreSQL provider. Without an explicit type, the
        # repository is filed under "ALL" and serves every database.
        database = repository_cls.meta_.database_type

        aggregate_name = _fully_qualified_name(part_of)

        self._repositories[aggregate_name][database] = repository_cls

    def close(self) -> None:
        """Close all provider connections and release resources."""
        if self._databases:
            for name, provider in self._databases.items():
                try:
                    provider._close()
                except Exception:  # one failing provider must not stop closing the rest
                    logger.exception("Error closing provider '%s'", name)
            logger.debug("All providers closed")

    def _initialize(self, connect: bool = True) -> None:
        """Build the providers from the domain's ``databases`` config.

        Raises:
            ConfigurationError: The config has databases and no `default`
                provider, names a provider class the registry cannot load,
                holds an adapter that fails the `Database` checks, or, when
                `connect` is true, holds a provider that does not answer a
                ping. On this or any other error, every adapter built so far
                is closed first.
        """
        # A second ``domain.init()`` would otherwise leak the connections of the
        # existing providers. The closed services are dropped, so a refused
        # init leaves none behind.
        self.close()
        self._databases = None
        self._connect = connect

        configured_providers = self.domain.config["databases"]
        provider_objects: dict[str, Database] = {}

        if configured_providers and isinstance(configured_providers, dict):
            if "default" not in configured_providers:
                raise ConfigurationError("You must define a 'default' provider")

            for provider_name, config in configured_providers.items():
                try:
                    provider_objects[provider_name] = self._build_provider(
                        provider_name, config, connect
                    )
                except Exception:
                    # The providers built before the failure never reach
                    # `self._databases`, so `close()` would not see them.
                    for built_name, built in provider_objects.items():
                        _close_quietly(built_name, built._adapter)
                    raise

        self._databases = provider_objects

    def _build_provider(
        self, provider_name: str, config: dict[str, Any], connect: bool
    ) -> Database:
        """Build the `Database` for one provider, and ping it when `connect` is true.

        Raises:
            ConfigurationError: The registry cannot load the provider class,
                the adapter fails the `Database` checks, or it does not answer
                the ping. On this or any other error after the adapter is
                built, the adapter is closed first.
        """
        provider_cls = database_registry.get(str(config.get("provider")))
        adapter = provider_cls(provider_name, self.domain, config)
        try:
            provider = Database(self.domain, provider_name, adapter)
            if connect and not provider.ping():
                raise ConfigurationError(
                    "Could not connect to database at "
                    f"{_without_password(config.get('database_uri'))}"
                )
        except Exception:
            _close_quietly(provider_name, adapter)
            raise
        return provider

    def validate_identity_capacity(self) -> None:
        """Refuse an identity a SQL provider cannot store.

        Checks every concrete aggregate, entity and projection whose provider
        is a SQLAlchemy provider. Models are built lazily, so without this
        check the first repository call would report the problem. ``Domain.init()`` runs
        the check to report it earlier.

        Raises:
            ConfigurationError: An element on a SQLAlchemy provider would get
                an identity its column cannot hold.
        """
        try:
            # SQLAlchemy is an optional extra. Without it, no SQL provider exists.
            from protean.adapters.database.sqlalchemy import (  # noqa: PLC0415
                SADatabase,
                _refuse_unstorable_identity,
            )
        except ImportError:
            return

        providers = self._databases or {}
        registry = self.domain.registry
        for records in (registry.aggregates, registry.entities, registry.projections):
            for record in records.values():
                # An abstract class builds no model, and an abstract entity
                # has no aggregate to take a database from.
                if record.cls.meta_.abstract:
                    continue
                database = element_database(record.cls)
                provider = providers.get(database) if database else None
                if provider is not None and isinstance(provider._adapter, SADatabase):
                    _refuse_unstorable_identity(record.cls, provider._adapter)

    def validate_database_types(
        self, elements: Iterable[type[Any]] | None = None
    ) -> None:
        """Refuse a repository or database model bound to an unknown database type.

        A repository may declare ``database_type="ALL"`` and a database model
        may leave it as ``None``. Any other value must be a string equal to
        the ``database_type`` of an adapter in the databases registry.

        Args:
            elements: The repositories and database models to check. Defaults
                to every one registered with the domain.

        Raises:
            ConfigurationError: A repository or database model declares a
                ``database_type`` that no registered adapter provides.
        """
        if elements is None:
            registry = self.domain.registry
            elements = [
                record.cls
                for records in (registry.repositories, registry.database_models)
                for record in records.values()
            ]
        unchecked = [
            element_cls
            for element_cls in elements
            if element_cls.meta_.database_type != _wildcard_database_type(element_cls)
        ]
        if not unchecked:
            return

        known = _known_database_types()
        for element_cls in unchecked:
            database_type = element_cls.meta_.database_type
            if not isinstance(database_type, str) or database_type not in known:
                raise ConfigurationError(
                    f"`{element_cls.__name__}` declares database_type "
                    f"`{database_type}`, which no registered database adapter "
                    f"provides. {_accepted_database_types(element_cls, known)}"
                )

    def get_connection(self, provider_name: str = "default") -> Any:
        """Return a connection from the provider named ``provider_name``.

        Raises:
            ConfigurationError: No provider is configured with that name.
        """
        if self._databases is None:
            self._initialize()

        assert self._databases is not None

        if provider_name not in self._databases:
            configured = sorted(self._databases.keys()) if self._databases else []
            raise ConfigurationError(
                f"No provider configured with name '{provider_name}'. "
                f"Configured providers: {', '.join(configured) or 'none'}"
            )
        return self._databases[provider_name].get_connection()

    def repository_for(self, part_of: type["OptionsMixin"]) -> BaseRepository:
        """Return a repository for ``part_of`` on its configured provider.

        A repository registered for the provider's database type comes first.
        Otherwise the repository registered for ``ALL`` serves. When no
        repository serves ``ALL``, the first lookup builds a generic one.

        Raises:
            ConfigurationError: The provider that ``part_of`` names is not
                configured, or ``element_database`` refuses its ``part_of``
                chain.
        """
        if self._databases is None:
            self._initialize()

        provider_name = element_database(part_of)
        assert self._databases is not None

        if provider_name not in self._databases:
            configured = sorted(self._databases.keys()) if self._databases else []
            raise ConfigurationError(
                f"No provider configured with name '{provider_name}'. "
                f"Configured providers: {', '.join(configured) or 'none'}"
            )
        provider = self._databases[provider_name]
        database = provider._database_type

        repositories = self._repositories.get(_fully_qualified_name(part_of), {})
        if "ALL" not in repositories:
            repositories = self._build_repositories(part_of)

        repository_cls = repositories.get(database) or repositories["ALL"]
        return repository_cls(self.domain, provider)

    def _build_repositories(
        self, part_of: type["OptionsMixin"]
    ) -> dict[str, type[BaseRepository]]:
        """Cache and return the repositories of ``part_of``, by database type."""
        aggregate_name = _fully_qualified_name(part_of)
        repositories = dict(self._repositories.get(aggregate_name, {}))
        for repository in self.domain.registry.repositories.values():
            if repository.cls.meta_.part_of.__name__ == part_of.__name__:
                repositories[repository.cls.meta_.database_type] = repository.cls

        if "ALL" not in repositories:
            repositories["ALL"] = self._construct_repository(part_of)

        # Another thread can look up the same aggregate, so the entry goes in
        # only when it is complete.
        self._repositories[aggregate_name] = repositories
        return repositories

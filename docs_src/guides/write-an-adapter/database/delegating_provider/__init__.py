# --8<-- [start:class]
from collections.abc import Mapping
from typing import Any

from protean import Domain
from protean.adapters.database.memory import MemoryDatabase, MemoryModel
from protean.infra import databases
from protean.port.dao import DAOPort
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SessionProtocol,
)
from protean.utils.query import RegisterLookupMixin


class DelegatingDatabase(RegisterLookupMixin, RawQueryDatabasePort):
    """A provider that hands every operation to the memory database.

    Replace the delegate calls with calls to your database's client.
    """

    # Selects the memory database models and repositories and the raw-query
    # language. Your adapter uses its own database's name.
    database_type = "memory"
    # The base class of the provider's database models. The registry refuses a
    # provider without one. Your adapter names its own model class.
    database_model_class = MemoryModel

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        self.config = config
        # Open your database's client here
        self._delegate = MemoryDatabase(name, domain, config)

    @property
    def capabilities(self) -> DatabaseCapabilities:
        """Declare only the behaviours the database supports."""
        return self._delegate.capabilities

    # Sessions
    def get_session(self) -> SessionProtocol:
        return self._delegate.get_session()

    def new_session(self) -> SessionProtocol:
        return self._delegate.new_session()

    def commit(self, session: SessionProtocol) -> None:
        self._delegate.commit(session)

    def rollback(self, session: SessionProtocol) -> None:
        self._delegate.rollback(session)

    def flush(self, session: SessionProtocol) -> None:
        self._delegate.flush(session)

    def flush_early(self, session: SessionProtocol) -> None:
        self._delegate.flush_early(session)

    # Connection and health
    def get_connection(self) -> object:
        return self._delegate.get_connection()

    def ping(self) -> bool:
        return self._delegate.ping()

    def health(self) -> DatabaseHealth:
        return self._delegate.health()

    def close(self) -> None:
        self._delegate.close()

    # Schema
    def create_schema(self) -> None:
        self._delegate.create_schema()

    def drop_schema(self) -> None:
        self._delegate.drop_schema()

    # Data access objects and database models
    def dao_for(
        self, entity_cls: type[Any], model_cls: type[DatabaseModelPort]
    ) -> DAOPort:
        # The memory DAO subclasses the DAO Port of each flag the memory
        # database declares
        return self._delegate.dao_for(entity_cls, model_cls)

    def model_for(
        self, entity_cls: type[Any], model_cls: type[Any] | None = None
    ) -> type[DatabaseModelPort]:
        return self._delegate.model_for(entity_cls, model_cls)

    # Raw queries, for RAW_QUERIES
    def raw(self, query: Any, data: Any = None) -> Any:
        return self._delegate.raw(query, data)

    # Deletes every record, for `protean db truncate` and test runs
    def clear(self) -> None:
        self._delegate.clear()


# --8<-- [end:class]


# --8<-- [start:lookups]
# Register the lookups the delegate's DAO evaluates, the required ones included
for lookup in MemoryDatabase.get_lookups().values():
    DelegatingDatabase.register_lookup(lookup)
# --8<-- [end:lookups]


# --8<-- [start:port-check]
_PORT_CHECK: type[DatabasePort] = DelegatingDatabase
_RAW_QUERY_PORT_CHECK: type[RawQueryDatabasePort] = DelegatingDatabase
# --8<-- [end:port-check]


# --8<-- [start:register]
def register() -> None:
    """Register the provider as `provider = "delegating_memory"`."""
    databases.register("delegating_memory", f"{__name__}.DelegatingDatabase")


# --8<-- [end:register]


# Lets a test run load the example with `-p delegating_provider`
register()

"""One registry per port, mapping an adapter name to its class.

An adapter package registers a name with a dotted class path, usually from a
``register()`` function it declares as an entry point in the port's group:

==================  ========================  ==========================
Instance            Entry-point group         Port type
==================  ========================  ==========================
``databases``       ``protean.databases``     ``DatabasePort``
``brokers``         ``protean.brokers``       ``BrokerPort``
``event_stores``    ``protean.event_stores``  ``EventStorePort``
``caches``          ``protean.caches``        ``CachePort``
==================  ========================  ==========================
"""

import logging
from collections.abc import Callable
from importlib import import_module, metadata
from typing import TYPE_CHECKING, cast

from protean.exceptions import ConfigurationError
from protean.port.dao import REQUIRED_LOOKUPS, LookupPort

if TYPE_CHECKING:
    # Runtime imports would cycle: the adapter modules import this one.
    from protean.port.broker import BrokerPort
    from protean.port.cache import CachePort
    from protean.port.database import DatabasePort
    from protean.port.event_store import EventStorePort

logger = logging.getLogger(__name__)


class AdapterRegistry[PortT]:
    """Registry of the adapter classes that implement one port.

    Registration stores a dotted class path and imports nothing. The first
    ``get()`` call loads every entry point in ``group`` and imports each module
    an entry point names. Later calls never repeat the discovery. A ``get()``
    after ``clear()`` loads no entry point again. Discovery overwrites a name registered before it with the entry
    point's class path.

    Args:
        group: The entry-point group whose ``register()`` functions are loaded.
        port_name: The port's display name, used in error messages.
        after_load: Called with the name and class after each successful
            ``get()``, for checks that apply to one port only.
        renamed_from: The group's earlier name. Discovery logs a warning that
            names each entry point still declared under it, and loads none.
    """

    def __init__(
        self,
        group: str,
        port_name: str,
        after_load: Callable[[str, type[PortT]], None] | None = None,
        renamed_from: str | None = None,
    ) -> None:
        self.group = group
        self.port_name = port_name
        self.after_load = after_load
        self.renamed_from = renamed_from
        self._paths: dict[str, str] = {}
        self._discovered = False

    def _discover_plugins(self) -> None:
        """Call the ``register()`` function of each entry point in the group once."""
        if self._discovered:
            return

        entry_points = metadata.entry_points()
        if self.renamed_from:
            self._warn_about_the_old_group(entry_points, self.renamed_from)

        for entry_point in entry_points.select(group=self.group):
            try:
                register_func = entry_point.load()
                register_func()
                logger.debug(f"Loaded {self.port_name} plugin: {entry_point.name}")
            except ImportError as e:
                # Usually a missing optional extra, which is a normal install.
                logger.debug(
                    f"Skipping {self.port_name} plugin '{entry_point.name}': {e}"
                )
            except Exception as e:  # noqa: BLE001 - a plugin is third-party code
                logger.warning(
                    f"Failed to load {self.port_name} plugin '{entry_point.name}': {e}"
                )

        self._discovered = True

    def _warn_about_the_old_group(
        self, entry_points: metadata.EntryPoints, old_group: str
    ) -> None:
        """Log a warning naming each entry point declared under ``old_group``."""
        stale = sorted(
            entry_point.name for entry_point in entry_points.select(group=old_group)
        )
        if stale:
            logger.warning(
                f"Ignoring {self.port_name} plugin(s) {', '.join(stale)}: the "
                f"entry-point group '{old_group}' is now '{self.group}'."
            )

    def register(self, name: str, class_path: str) -> None:
        """Map ``name`` to the dotted path of an adapter class.

        Logs a warning when ``name`` is already registered, then overwrites it.
        """
        if name in self._paths:
            logger.warning(
                f"{self.port_name.capitalize()} '{name}' is already registered, "
                f"overwriting."
            )

        self._paths[name] = class_path
        logger.debug(f"Registered {self.port_name} '{name}' -> {class_path}")

    def get(self, name: str) -> type[PortT]:
        """Import and return the adapter class registered under ``name``.

        Raises:
            ConfigurationError: ``name`` is not registered, its class path is
                not an absolute ``module.ClassName`` path, importing the module
                raises ``ImportError``, the module has no such class, the class
                leaves abstract members unimplemented, or the ``after_load``
                check rejects the class. The databases registry rejects a
                provider class that lacks a required lookup or a
                ``database_model_class``.
        """
        self._discover_plugins()

        if name not in self._paths:
            available = ", ".join(sorted(self._paths)) if self._paths else "none"
            raise ConfigurationError(
                f"Unknown {self.port_name} '{name}'. Available: {available}. "
                f"Ensure the package that provides it is installed."
            )

        class_path = self._paths[name]
        module_path, _, class_name = class_path.rpartition(".")
        if not module_path or module_path.startswith("."):
            raise ConfigurationError(
                f"Failed to load {self.port_name} '{name}' from '{class_path}': "
                f"expected an absolute dotted path of the form 'module.ClassName'."
            )

        try:
            adapter_cls = cast(
                "type[PortT]", getattr(import_module(module_path), class_name)
            )
        except (ImportError, AttributeError) as e:
            raise ConfigurationError(
                f"Failed to load {self.port_name} '{name}' from '{class_path}': {e}. "
                f"Ensure the required dependencies are installed."
            ) from e

        missing = sorted(getattr(adapter_cls, "__abstractmethods__", frozenset()))
        if missing:
            raise ConfigurationError(
                f"{self.port_name.capitalize()} '{name}' ({class_path}) does not "
                f"implement: {', '.join(missing)}."
            )

        if self.after_load is not None:
            self.after_load(name, adapter_cls)

        return adapter_cls

    def list(self) -> dict[str, str]:
        """Return a copy of the registered names and their class paths."""
        return self._paths.copy()

    def clear(self) -> None:
        """Remove every registered name."""
        self._paths.clear()


def _check_required_lookups(name: str, provider_cls: type["DatabasePort"]) -> None:
    """Check that ``provider_cls`` registers every lookup in ``REQUIRED_LOOKUPS``.

    Raises:
        ConfigurationError: A required lookup is missing, or its class does not
            subclass ``LookupPort``. The error message names the provider and
            each such lookup.
    """
    lookups = provider_cls.get_lookups()
    missing = sorted(REQUIRED_LOOKUPS - set(lookups))
    if missing:
        raise ConfigurationError(
            f"Database provider '{name}' ({provider_cls.__name__}) does not "
            f"register required lookups: {', '.join(missing)}."
        )
    # `LookupPort` is not runtime-checkable, so the check reads the MRO.
    not_ports = sorted(
        lookup_name
        for lookup_name in REQUIRED_LOOKUPS
        if LookupPort not in getattr(lookups[lookup_name], "__mro__", ())
    )
    if not_ports:
        raise ConfigurationError(
            f"Database provider '{name}' ({provider_cls.__name__}) registers "
            f"required lookups that do not subclass LookupPort: "
            f"{', '.join(not_ports)}."
        )


def _check_database_model_class(name: str, provider_cls: type["DatabasePort"]) -> None:
    """Check that ``provider_cls`` names its model class in ``database_model_class``.

    Raises:
        ConfigurationError: ``database_model_class`` is missing or is not a
            ``BaseDatabaseModel`` subclass.
    """
    from protean.core.database_model import BaseDatabaseModel  # noqa: PLC0415

    model_cls = getattr(provider_cls, "database_model_class", None)
    if not (isinstance(model_cls, type) and issubclass(model_cls, BaseDatabaseModel)):
        raise ConfigurationError(
            f"Database provider '{name}' ({provider_cls.__name__}) does not set "
            f"database_model_class to a BaseDatabaseModel subclass."
        )


def _check_database_provider(name: str, provider_cls: type["DatabasePort"]) -> None:
    """Run every load check of the databases registry on ``provider_cls``.

    Raises:
        ConfigurationError: A check in ``_check_required_lookups`` or
            ``_check_database_model_class`` fails.
    """
    _check_required_lookups(name, provider_cls)
    _check_database_model_class(name, provider_cls)


databases: AdapterRegistry["DatabasePort"] = AdapterRegistry(
    "protean.databases",
    "database provider",
    after_load=_check_database_provider,
    renamed_from="protean.providers",
)
brokers: AdapterRegistry["BrokerPort"] = AdapterRegistry("protean.brokers", "broker")
event_stores: AdapterRegistry["EventStorePort"] = AdapterRegistry(
    "protean.event_stores", "event store"
)
caches: AdapterRegistry["CachePort"] = AdapterRegistry("protean.caches", "cache")

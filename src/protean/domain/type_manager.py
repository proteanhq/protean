"""Assign event and command type strings, build upcaster chains, make fact events."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from protean.core.aggregate import element_to_fact_event
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.utils import DomainObjects, fqn
from protean.utils.upcasting import UpcasterChain, upcaster_event_name

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class TypeManager:
    """Hold the type string map and the upcaster chain of a domain.

    ``Domain.__init__()`` creates one. ``Domain.init()`` calls it to assign type
    strings and build upcaster chains.

    Args:
        domain: The domain that owns the events and commands.

    Attributes:
        events_and_commands: Maps each type string to its event or command
            class.
        upcaster_chain: The built upcaster chain for schema evolution.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        self.events_and_commands: dict[str, type[BaseCommand | BaseEvent]] = {}
        self.upcaster_chain: UpcasterChain = UpcasterChain()

    @property
    def upcasters(self) -> list[type[BaseUpcaster]]:
        """Return the upcaster classes in the domain registry."""
        registry = self._domain._domain_registry
        return [
            cast(type[BaseUpcaster], record.cls)
            for record in registry._elements[DomainObjects.UPCASTER.value].values()
        ]

    def set_and_record_types(self) -> None:
        """Set ``__type__`` on each registered event and command, and record it.

        The format is ``DomainName.ClassName.version``, such as
        ``Authentication.UserRegistered.v1``.
        """
        registry = self._domain._domain_registry
        for element_type in [DomainObjects.EVENT, DomainObjects.COMMAND]:
            for element in registry._elements[element_type.value].values():
                type_string = (
                    f"{self._domain.camel_case_name}."
                    f"{element.cls.__name__}."
                    f"v{element.cls.__version__}"
                )

                element.cls.__type__ = type_string
                self.events_and_commands[type_string] = element.cls

    def validate_unique_type_names(self) -> None:
        """Require each event and command class name to be unique in the domain.

        A type string holds the domain name, the class name and the version, so
        two classes with one name share a base type at any version. Their
        upcasters would then join one chain, and a stored message of one class
        could load as the other.

        Raises:
            ConfigurationError: Two or more registered events or commands share
                a class name. The message names each class by qualified name.
        """
        registry = self._domain._domain_registry
        classes_by_name: dict[str, set[str]] = {}
        for element_type in [DomainObjects.EVENT, DomainObjects.COMMAND]:
            for element in registry._elements[element_type.value].values():
                classes_by_name.setdefault(element.cls.__name__, set()).add(
                    fqn(element.cls)
                )

        collisions = [
            f"`{name}` ({', '.join(sorted(qualified_names))})"
            for name, qualified_names in sorted(classes_by_name.items())
            if len(qualified_names) > 1
        ]
        if collisions:
            raise ConfigurationError(
                {
                    "element": (
                        f"Events and commands in domain `{self._domain.name}` "
                        "must have unique class names: "
                        + "; ".join(collisions)
                        + ". Rename one class, or keep the newest version and "
                        "add an upcaster from each older one."
                    )
                }
            )

    def _populate_chain(self, chain: UpcasterChain) -> None:
        """Register every upcaster as an edge on ``chain`` and build it.

        ``set_and_record_types`` must run first, because the build needs the
        event type strings. ``build_chains`` raises ``ConfigurationError`` on a
        duplicate, cyclic or non-convergent chain.
        """
        for upcaster_cls in self.upcasters:
            # event_type may be an Event class or a forward-reference string.
            # Resolving by name is safe for both: build_chains raises
            # ConfigurationError when the named event is not registered.
            event_name = upcaster_event_name(upcaster_cls.meta_.event_type)
            event_base_type = f"{self._domain.camel_case_name}.{event_name}"

            chain.register_upcaster(
                event_base_type=event_base_type,
                from_version=upcaster_cls.meta_.from_version,
                to_version=upcaster_cls.meta_.to_version,
                upcaster_cls=upcaster_cls,
            )

        chain.build_chains(self.events_and_commands)

    def build_upcaster_chains(self) -> None:
        """Rebuild the upcaster chain that deserialization uses.

        Call it after ``set_and_record_types()``. Each call starts from an empty
        chain, so no stale edge from an earlier, possibly failed, build remains.

        Raises:
            ConfigurationError: The upcasters form a duplicate, cyclic or
                non-convergent chain, or a chain that misses the event's
                current version.
        """
        self.upcaster_chain = UpcasterChain()
        self._populate_chain(self.upcaster_chain)

    def validate_upcaster_chains(self) -> None:
        """Validate the upcaster chains on a new chain that is then discarded.

        ``check()`` calls it to report a malformed chain as a structured error.
        The runtime chain stays unchanged.

        Raises:
            ConfigurationError: The upcasters form a duplicate, cyclic or
                non-convergent chain, or a chain that misses the event's
                current version.
        """
        self._populate_chain(UpcasterChain())

    def register_external_event(
        self, event_cls: type[BaseEvent], type_string: str
    ) -> None:
        """Map an external event type string to an event class.

        The event class is not added to the domain registry.
        """
        if (
            not issubclass(event_cls, BaseEvent)
            or event_cls.element_type != DomainObjects.EVENT
        ):
            raise IncorrectUsageError(f"Class `{event_cls.__name__}` is not an Event")

        self.events_and_commands[type_string] = event_cls
        event_cls.__type__ = type_string

    def generate_fact_event_classes(self) -> None:
        """Register a fact event class for each aggregate with ``fact_events`` on."""
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.AGGREGATE.value].values():
            if element.cls.meta_.fact_events:
                event_cls = element_to_fact_event(element.cls)
                registered = self._domain.register(
                    event_cls,
                    auto_generated=True,
                    part_of=element.cls,
                )
                # ``register`` rejects the framework-internal ``is_fact_event``
                # option. Nothing reads it before check time, so setting it after
                # registration is safe.
                registered.meta_.is_fact_event = True

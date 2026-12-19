"""Assign event and command type strings, build upcaster chains, make fact events."""

from __future__ import annotations

import logging
import os
import sys
from typing import TYPE_CHECKING, cast

from protean.core.aggregate import element_to_fact_event
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.process_manager import transition_event_name
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.utils import DomainObjects, fqn
from protean.utils.class_form import EXTERNAL_EVENT, HELD_BY
from protean.utils.upcasting import UpcasterChain, upcaster_event_name

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def _source_file(cls: type) -> str | None:
    """Return the resolved path of the file that defines ``cls``, if it has one."""
    module = sys.modules.get(cls.__module__)
    path = getattr(module, "__file__", None)
    return os.path.realpath(path) if path else None


def _double_imports(keys: list[type]) -> list[str]:
    """Return each pair of classes that share a file and a qualified name.

    Such a pair is one class definition that Python imported twice, under two
    module paths.
    """
    seen: dict[tuple[str, str], type] = {}
    pairs: list[str] = []
    for key in keys:
        path = _source_file(key)
        if path is None:
            continue
        origin = seen.setdefault((path, key.__qualname__), key)
        # One module path means the file defines the name twice.
        if origin.__module__ != key.__module__:
            pairs.append(f"`{fqn(origin)}` and `{fqn(key)}`")
    return pairs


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

        Raises:
            IncorrectUsageError: When this domain or another live domain mapped
                an event with ``register_external_event()`` under another type
                string.
        """
        registry = self._domain._domain_registry
        for element_type in [DomainObjects.EVENT, DomainObjects.COMMAND]:
            for element in registry._elements[element_type.value].values():
                type_string = _own_type_string(self._domain, element.cls)
                own_mapping = self._domain._mapped_external.get(element.cls)
                if own_mapping is not None and own_mapping != type_string:
                    raise _second_type_string(
                        element.cls, self._domain, own_mapping, type_string
                    )
                for mapper, mapped in _live_mappings(element.cls, self._domain):
                    if mapped != type_string:
                        raise _type_string_conflict(
                            element.cls,
                            (self._domain, type_string),
                            (mapper, mapped),
                        )

                element.cls.__type__ = type_string
                self.events_and_commands[type_string] = element.cls

    def validate_unique_type_names(self) -> None:
        """Require each event and command class name to be unique in the domain.

        A type string holds the domain name, the class name and the version, so
        two classes with one name share a base type at any version. Their
        upcasters would then join one chain, and a stored message of one class
        could load as the other. The check counts the fact event of each
        aggregate with ``fact_events`` on and the transition event of each
        process manager, by the names Protean gives them.

        Raises:
            ConfigurationError: Two or more events or commands share a class
                name. The message names each class by kind and qualified name.
        """
        classes_by_name = self._classes_by_type_name()

        collisions: list[str] = []
        double_imports: list[str] = []
        for name, labels in sorted(classes_by_name.items()):
            if len(labels) < 2:
                continue
            collisions.append(f"`{name}` ({', '.join(sorted(labels.values()))})")
            double_imports.extend(_double_imports(list(labels)))

        if not collisions:
            return

        message = (
            f"Events and commands in domain `{self._domain.name}` must have "
            f"unique class names: {'; '.join(collisions)}. Rename one class, or "
            "keep the newest version and add an upcaster from each older one."
        )
        if double_imports:
            # One file imported under two module paths gives two class objects
            # with one name, and renaming a class would not help.
            message += (
                f" {'; '.join(sorted(double_imports))} are one class imported "
                "under two module paths. Import each module under one path."
            )
        raise ConfigurationError({"element": message})

    def _classes_by_type_name(self) -> dict[str, dict[type, str]]:
        """Map each type name to its classes, each with a label for messages.

        A registered class is keyed by itself. A fact event or transition event
        is keyed by the aggregate or process manager it belongs to, because the
        registry keys generated classes by a qualified name that two owners
        with one name share.
        """
        registry = self._domain._domain_registry
        classes_by_name: dict[str, dict[type, str]] = {}

        def add(name: str, key: type, label: str) -> None:
            classes_by_name.setdefault(name, {})[key] = label

        for element_type in [DomainObjects.EVENT, DomainObjects.COMMAND]:
            kind = element_type.value.lower()
            for record in registry._elements[element_type.value].values():
                if not record.auto_generated:
                    add(record.cls.__name__, record.cls, f"{kind} {fqn(record.cls)}")

        for record in registry._elements[DomainObjects.AGGREGATE.value].values():
            if record.cls.meta_.fact_events:
                add(
                    f"{record.cls.__name__}FactEvent",
                    record.cls,
                    f"fact event of aggregate {fqn(record.cls)}",
                )

        for record in registry._elements[DomainObjects.PROCESS_MANAGER.value].values():
            add(
                transition_event_name(record.cls),
                record.cls,
                f"transition event of process manager {fqn(record.cls)}",
            )

        return classes_by_name

    def _populate_chain(self, chain: UpcasterChain) -> None:
        """Register every upcaster as an edge on ``chain`` and build it.

        ``set_and_record_types`` must run first, because the build needs the
        event type strings. ``build_chains`` raises ``ConfigurationError`` on a
        duplicate, cyclic or non-convergent chain.
        """
        # External events map other domains' type strings. An upcaster chain is
        # keyed under this domain, so an external namesake must not count.
        prefix = f"{self._domain.camel_case_name}."
        registered = {
            cls
            for type_string, cls in self.events_and_commands.items()
            if type_string.startswith(prefix)
        }
        for upcaster_cls in self.upcasters:
            # event_type may be an Event class or a forward-reference string.
            # Resolving by name is safe for both: build_chains raises
            # ConfigurationError when the named event is not registered.
            event_type = upcaster_cls.meta_.event_type
            event_name = upcaster_event_name(event_type)
            event_base_type = f"{self._domain.camel_case_name}.{event_name}"
            # The name resolves, but to another class with the same name.
            if (
                isinstance(event_type, type)
                and event_type not in registered
                and any(cls.__name__ == event_name for cls in registered)
            ):
                raise ConfigurationError(
                    f"Upcaster `{fqn(upcaster_cls)}` targets "
                    f"`{fqn(event_type)}`, which is not registered with "
                    f"domain `{self._domain.name}`. The registered event or "
                    f"command named `{event_name}` is another class."
                )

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

        Raises:
            IncorrectUsageError: When ``event_cls`` is no event. Also when
                this domain mapped it under another type string, or holds it
                and gives it another type string at ``init()``. Also when
                another live domain gave it another type string, through
                ``init()`` of the domain that holds it or through its own
                mapping. A refused call changes nothing and leaves a closed
                domain closed.
        """
        if (
            not issubclass(event_cls, BaseEvent)
            or event_cls.element_type != DomainObjects.EVENT
        ):
            raise IncorrectUsageError(f"Class `{event_cls.__name__}` is not an Event")

        own = self._domain._mapped_external.get(event_cls)
        if own is None and self._holds(event_cls):
            # ``close()`` gives the class back its version before registration,
            # so read the string ``init()`` recorded when there is one.
            own = _recorded_type_string(self._domain, event_cls) or _own_type_string(
                self._domain, event_cls
            )
        if own is not None and own != type_string:
            raise _second_type_string(event_cls, self._domain, own, type_string)

        held = _held_type_string(event_cls, self._domain)
        others = [held] if held is not None else []
        others.extend(_live_mappings(event_cls, self._domain))
        for other, other_string in others:
            if other_string != type_string:
                raise _type_string_conflict(
                    event_cls, (other, other_string), (self._domain, type_string)
                )

        self._domain._reopen()
        self._domain._mapped_external[event_cls] = type_string
        self.events_and_commands[type_string] = event_cls
        event_cls.__type__ = type_string
        # The class builds with no domain that holds it while a domain that
        # mapped it is open.
        mappers = event_cls.__dict__.get(EXTERNAL_EVENT)
        if mappers is None:
            mappers = []
            setattr(event_cls, EXTERNAL_EVENT, mappers)
        if self._domain not in mappers:
            mappers.append(self._domain)

    def _holds(self, event_cls: type) -> bool:
        """Return whether ``event_cls`` is in this domain's event registry now.

        ``close()`` keeps the registry. Before ``init()``, an event that folder
        traversal registers at ``init()`` is not in it yet.
        """
        registry = self._domain._domain_registry
        return any(
            record.cls is event_cls
            for record in registry._elements[DomainObjects.EVENT.value].values()
        )

    def generate_fact_event_classes(self) -> None:
        """Register a fact event class for each aggregate with ``fact_events`` on."""
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.AGGREGATE.value].values():
            if element.cls.meta_.fact_events:
                event_cls = element_to_fact_event(element.cls)
                registered = self._domain._register_framework_element(
                    event_cls,
                    auto_generated=True,
                    part_of=element.cls,
                )
                # Registration rejects the framework-internal ``is_fact_event``
                # option. Nothing reads it before check time, so setting it after
                # registration is safe.
                registered.meta_.is_fact_event = True


def _live_mappings(event_cls: type, domain: Domain) -> list[tuple[Domain, str]]:
    """Return each live domain other than *domain* that mapped *event_cls*, with its string."""
    return [
        (mapper, mapper._mapped_external[event_cls])
        for mapper in event_cls.__dict__.get(EXTERNAL_EVENT, ())
        if mapper is not domain
        and not mapper._closed
        and event_cls in mapper._mapped_external
    ]


def _held_type_string(event_cls: type, domain: Domain) -> tuple[Domain, str] | None:
    """Return the live domain other than *domain* that holds *event_cls* and set its type.

    The domain sets the type string at ``init()``, so ``None`` comes back
    before it. A holder that mapped the class itself also returns ``None``,
    because :func:`_live_mappings` returns its mapping.
    """
    holder = event_cls.__dict__.get(HELD_BY)
    if (
        holder is None
        or holder is domain
        or holder._closed
        or event_cls in holder._mapped_external
    ):
        return None
    type_string = _recorded_type_string(holder, event_cls)
    return (holder, type_string) if type_string is not None else None


def _recorded_type_string(domain: Domain, cls: type) -> str | None:
    """Return the type string *domain* recorded at ``init()`` for a class it holds.

    ``close()`` keeps the record, and ``None`` comes back before ``init()``.
    """
    for type_string, recorded in domain._type_manager.events_and_commands.items():
        if recorded is cls and domain._mapped_external.get(cls) != type_string:
            return type_string
    return None


def _own_type_string(domain: Domain, cls: type[BaseCommand | BaseEvent]) -> str:
    """Return the type string *domain* sets at ``init()`` for a class it holds."""
    return f"{domain.camel_case_name}.{cls.__name__}.v{cls.__version__}"


def _second_type_string(
    event_cls: type, domain: Domain, first: str, second: str
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Domain `{domain.name}` gives `{event_cls.__name__}` the type string "
        f"`{first}`, so it cannot also give it `{second}`. A domain gives a "
        f"class one type string."
    )


def _type_string_conflict(
    event_cls: type, first: tuple[Domain, str], second: tuple[Domain, str]
) -> IncorrectUsageError:
    (first_domain, first_string), (second_domain, second_string) = first, second
    second_name = (
        f"another domain named `{second_domain.name}`"
        if second_domain.name == first_domain.name
        else f"domain `{second_domain.name}`"
    )
    return IncorrectUsageError(
        f"Domain `{first_domain.name}` gives `{event_cls.__name__}` the type "
        f"string `{first_string}`, and {second_name} gives it "
        f"`{second_string}`. Every live domain that holds or maps a class "
        f"uses one type string for it."
    )

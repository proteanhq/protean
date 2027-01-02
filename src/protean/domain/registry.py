"""Registry that holds a domain's registered elements by type."""

import logging
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, cast, override

import inflection

from protean.exceptions import NotSupportedError
from protean.utils import DomainObjects, _fully_qualified_name
from protean.utils.container import Element

logger = logging.getLogger(__name__)


class _ElementClass(Protocol):
    """Structural type for a registered element class.

    Each concrete element subclass declares an ``element_type`` class attribute,
    a :class:`DomainObjects` member. The ``Element`` base lacks it. This
    Protocol shows that attribute to static checkers after
    :meth:`_DomainRegistry._is_invalid_element_cls` has checked it at runtime.
    """

    element_type: ClassVar[DomainObjects]
    __name__: str


# Computed once, because pluralizing is slow and ``init()`` reads every name.
_PROPERTIES: dict[str, str] = {
    inflection.pluralize(
        inflection.underscore(element_type.value.lower())
    ): element_type.value
    for element_type in DomainObjects
}


def properties() -> dict[str, str]:
    """Map each registry property name to its element type.

    Each property name is the element type in snake case, pluralized. The
    registry exposes all elements of that type under the name, for example
    ``registry.aggregates`` and ``registry.value_objects``.

    Returns:
        A dict of property name to element type value, such as
        ``{"aggregates": "AGGREGATE", "value_objects": "VALUE_OBJECT", ...}``.
    """
    return dict(_PROPERTIES)


@dataclass(slots=True)
class DomainRecord:
    """A record of a registered domain element.

    Attributes:
        name: The class name.
        qualname: The fully qualified name of the class.
        class_type: The element type value, such as ``"AGGREGATE"``.
        cls: The element class.
        internal: Whether the framework registered the element for its own use.
        auto_generated: Whether the framework generated the element.
    """

    name: str
    qualname: str
    class_type: str
    cls: Any
    internal: bool = False
    auto_generated: bool = False

    @override
    def __repr__(self) -> str:
        return f"<class {self.name}: {self.qualname} ({self.class_type})>"


class _DomainRegistry:
    """Registry of a domain's elements, with one property per element type.

    Each property, such as ``aggregates``, returns the elements of that type. An
    element marked internal is for the framework's own use, and the properties
    leave it out.
    """

    __slots__ = ("_elements", "_elements_by_name")

    if TYPE_CHECKING:
        # The module sets these properties with ``setattr`` at import time.
        # Declaring them here lets mypy and pyright see them.
        aggregates: dict[str, DomainRecord]
        application_services: dict[str, DomainRecord]
        commands: dict[str, DomainRecord]
        command_handlers: dict[str, DomainRecord]
        database_models: dict[str, DomainRecord]
        domain_services: dict[str, DomainRecord]
        entities: dict[str, DomainRecord]
        events: dict[str, DomainRecord]
        event_handlers: dict[str, DomainRecord]
        event_sourced_repositories: dict[str, DomainRecord]
        process_managers: dict[str, DomainRecord]
        projections: dict[str, DomainRecord]
        projectors: dict[str, DomainRecord]
        queries: dict[str, DomainRecord]
        query_handlers: dict[str, DomainRecord]
        repositories: dict[str, DomainRecord]
        subscribers: dict[str, DomainRecord]
        upcasters: dict[str, DomainRecord]
        value_objects: dict[str, DomainRecord]

    def __init__(self) -> None:
        self._elements: dict[str, dict[str, DomainRecord]] = {}
        self._elements_by_name: dict[str, list[DomainRecord]] = {}

        for element_type in DomainObjects:
            self._elements[element_type.value] = {}

    def _reset(self) -> None:
        self._elements.clear()
        self._elements_by_name.clear()
        for element_type in DomainObjects:
            self._elements[element_type.value] = {}

    def _is_invalid_element_cls(self, element_cls: type[Element]) -> bool:
        element_type = getattr(element_cls, "element_type", None)
        return (
            element_type is None
            or not isinstance(element_type, Enum)
            or element_type.name not in DomainObjects.__members__
        )

    def register_element(
        self,
        element_cls: type[Element],
        internal: bool = False,
        auto_generated: bool = False,
    ) -> None:
        """Register an element class under its fully qualified name.

        The registry replaces an existing class of the same name, and its
        ``internal`` and ``auto_generated`` marks, with the new ones. It logs the
        replacement as a warning, or at DEBUG when the framework generated both
        classes. ``internal`` marks an element for the framework's own use,
        which the element-type properties leave out.
        ``auto_generated`` marks an element that the framework generated.
        """
        if self._is_invalid_element_cls(element_cls):
            raise NotSupportedError(
                f"Element `{element_cls.__name__}` is not a valid element class"
            )

        # ``_is_invalid_element_cls`` checked ``element_type`` above.
        element = cast(_ElementClass, element_cls)

        element_name = _fully_qualified_name(element_cls)

        element_dict = self._elements[element.element_type.value]
        if element_name in element_dict:
            existing = element_dict[element_name]
            if existing.cls is not element_cls:
                # The framework can generate the same class again, for example in
                # a second ``init()``, so this replacement is expected.
                expected = existing.auto_generated and auto_generated
                logger.log(
                    logging.DEBUG if expected else logging.WARNING,
                    f"Replacing Element `{element_name}` in the registry "
                    f"with a different class object",
                )
                existing.cls = element_cls
                existing.internal = internal
                existing.auto_generated = auto_generated
            else:
                logger.debug(f"Element {element_name} was already in the registry")
        else:
            element_record = DomainRecord(
                name=element_cls.__name__,
                qualname=element_name,
                class_type=element.element_type.value,
                cls=element_cls,
                internal=internal,
                auto_generated=auto_generated,
            )

            element_dict[element_name] = element_record

            # Classes in different modules can share a name.
            if element_cls.__name__ in self._elements_by_name:
                self._elements_by_name[element_cls.__name__].append(element_record)
            else:
                self._elements_by_name[element_cls.__name__] = [element_record]

            logger.debug(
                f"Registered Element {element_name} with Domain as a {element.element_type.value}"
            )

    def is_internal(self, element_cls: type[Any]) -> bool:
        """Return True if the framework registered ``element_cls`` for its own use.

        The outbox and the processed-message records are examples. An
        unregistered class is not internal.
        """
        record = self._elements[element_cls.element_type.value].get(
            _fully_qualified_name(element_cls)
        )
        return record is not None and record.internal

    def _holds(self, element_cls: type[Any]) -> bool:
        """Return whether ``element_cls`` itself is registered, not only its name."""
        record = self._elements[element_cls.element_type.value].get(
            _fully_qualified_name(element_cls)
        )
        return record is not None and record.cls is element_cls

    @property
    def elements(self) -> dict[str, list[Any]]:
        """Map each property name, such as ``"aggregates"``, to its element classes.

        Internal elements and element types with no elements are left out.
        """
        elems = {}
        for name, element_type in properties().items():
            items = [
                record.cls
                for record in self._elements[element_type].values()
                if not record.internal
            ]

            if items:
                elems[name] = items

        return elems

    def _public_elements(self, element_type: str) -> dict[str, DomainRecord]:
        return {
            qname: record
            for qname, record in self._elements[element_type].items()
            if not record.internal
        }

    @override
    def __repr__(self) -> str:
        return f"<DomainRegistry: {self.elements}>"


def _create_element_property(element_type: str) -> property:
    def getter(self: "_DomainRegistry") -> dict[str, DomainRecord]:
        return self._public_elements(element_type)

    return property(getter)


# Callers then read elements by type and need no knowledge of the storage layout.
for name, element_type in properties().items():
    prop = _create_element_property(element_type)
    setattr(_DomainRegistry, name, prop)

"""Event Upcaster module for schema evolution.

Upcasters transform raw event data from an old schema version to a newer one,
allowing stored events to be deserialized even after the event class evolves.

Example::

    @domain.upcaster(event_type=OrderPlaced, from_version=1, to_version=2)
    class UpcastOrderPlacedV1ToV2(BaseUpcaster):
        def upcast(self, data: dict) -> dict:
            data["currency"] = "USD"
            return data
"""

import logging
from abc import abstractmethod
from typing import Any, ClassVar, Self, TypeVar

from typing_extensions import override

from protean.core.event import BaseEvent
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _derive_element_class
from protean.utils.container import Element, OptionsMixin

logger = logging.getLogger(__name__)


class BaseUpcaster(Element, OptionsMixin):
    """Base class for event upcasters.

    Subclasses must implement ``upcast()`` which receives the raw event
    payload dict (as stored in the event store) and returns a transformed
    dict compatible with the target version's schema.

    **Meta Options**

    | Option | Type | Description |
    |--------|------|-------------|
    | ``event_type`` | ``type`` | The event class this upcaster targets (current version). |
    | ``from_version`` | ``int`` | Source version number (e.g. ``1``). |
    | ``to_version`` | ``int`` | Target version number (e.g. ``2``). |
    """

    element_type: ClassVar[str] = DomainObjects.UPCASTER

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseUpcaster:
            raise NotSupportedError("BaseUpcaster cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("event_type", None),
        ("from_version", None),
        ("to_version", None),
    ]

    @abstractmethod
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        """Transform event data from ``from_version`` to ``to_version``.

        Args:
            data: The raw event payload dictionary as stored.

        Returns:
            The transformed payload dictionary compatible with ``to_version``.
        """
        ...


_T = TypeVar("_T", bound=OptionsMixin)


def upcaster_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Validate and derive an upcaster class from *element_cls*."""
    element_cls = _derive_element_class(element_cls, BaseUpcaster, **opts)

    # --- Validate required options ---
    if not element_cls.meta_.event_type:
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}` must specify `event_type`"
        )

    if not element_cls.meta_.from_version:
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}` must specify `from_version`"
        )

    if not element_cls.meta_.to_version:
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}` must specify `to_version`"
        )

    # event_type must be a BaseEvent subclass or a string forward reference. A
    # string is resolved by name when the chain is built (see
    # TypeManager._populate_chain); an unregistered name fails cleanly there.
    event_type = element_cls.meta_.event_type
    if not isinstance(event_type, str) and not (
        isinstance(event_type, type) and issubclass(event_type, BaseEvent)
    ):
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}` event_type must be an Event class "
            f"or a string reference to one, got `{event_type}`"
        )

    # from_version and to_version must be positive integers
    for attr in ("from_version", "to_version"):
        val = getattr(element_cls.meta_, attr)
        if not isinstance(val, int) or val < 1:
            raise IncorrectUsageError(
                f"Upcaster `{element_cls.__name__}` `{attr}` must be a positive "
                f"integer, got `{val!r}`"
            )

    # from_version and to_version must differ
    if element_cls.meta_.from_version == element_cls.meta_.to_version:
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}`: "
            f"from_version and to_version must differ"
        )

    return element_cls

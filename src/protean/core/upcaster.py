"""The upcaster base class and the factory that registers an upcaster."""

import logging
from abc import abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

from protean.core.event import Event
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _derive_element_class
from protean.utils.container import Element, OptionsMixin

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class Upcaster(Element, OptionsMixin):
    """Base class for upcasters, which convert stored event payloads to a newer schema.

    A subclass implements ``upcast()``. It takes the raw event payload as the
    event store holds it. It returns a payload that fits the schema of
    ``to_version``. Protean can then deserialize events stored before the event
    class changed.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other upcasters. A class statement does not register it in a domain. |
    | ``event_type`` | ``type`` or ``str`` | Required | The current event class this upcaster converts payloads for, as the class or its name. Protean resolves a name when it builds the upcaster chain. A name that matches no event raises ``ConfigurationError``. |
    | ``from_version`` | ``int`` | Required | The version of the payload ``upcast()`` reads, a positive integer. |
    | ``to_version`` | ``int`` | Required | The version of the payload ``upcast()`` returns, a positive integer other than ``from_version``. |

    Example::

        class UpcastOrderPlacedV1ToV2(
            Upcaster, event_type=OrderPlaced, from_version=1, to_version=2
        ):
            def upcast(self, data: dict) -> dict:
                data["currency"] = "USD"
                return data
    """

    element_type: ClassVar[str] = DomainObjects.UPCASTER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            event_type: type | str | None = None,
            from_version: int | None = None,
            to_version: int | None = None,
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is Upcaster:
            raise NotSupportedError("Upcaster cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("event_type", None),
        ("from_version", None),
        ("to_version", None),
    ]

    @abstractmethod
    def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
        """Return the event payload ``data`` converted to the schema of ``to_version``.

        Protean calls it each time it reads an event stored at ``from_version``.
        The method can change ``data`` in place or return a new dict. When
        ``data`` is the stored payload, a change in place also changes the
        ``data`` of the ``Message`` being read. Return a new dict when your code
        converts one ``Message`` more than once.

        Args:
            data: The raw event payload at ``from_version``. It is the stored
                payload, or the dict that the previous upcaster of the chain
                returned. Each stored value is in its serialized form, such as
                text for a ``datetime``.
        """
        ...


def upcaster_factory[T: OptionsMixin](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build an upcaster class from ``element_cls`` and its options."""
    element_cls = _derive_element_class(element_cls, Upcaster, **opts)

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

    # A string ``event_type`` is a forward reference to an event class.
    # ``TypeManager._populate_chain`` resolves it by name when it builds the
    # chain, and raises ``ConfigurationError`` there for an unregistered name.
    event_type = element_cls.meta_.event_type
    if not isinstance(event_type, str) and not (
        isinstance(event_type, type) and issubclass(event_type, Event)
    ):
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}` event_type must be an Event class "
            f"or a string reference to one, got `{event_type}`"
        )

    for attr in ("from_version", "to_version"):
        val = getattr(element_cls.meta_, attr)
        # ``bool`` is a subclass of ``int``, so ``True`` would pass as 1.
        if isinstance(val, bool) or not isinstance(val, int) or val < 1:
            raise IncorrectUsageError(
                f"Upcaster `{element_cls.__name__}` `{attr}` must be a positive "
                f"integer, got `{val!r}`"
            )

    if element_cls.meta_.from_version == element_cls.meta_.to_version:
        raise IncorrectUsageError(
            f"Upcaster `{element_cls.__name__}`: "
            f"from_version and to_version must differ"
        )

    return element_cls

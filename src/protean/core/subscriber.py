"""The subscriber base class and the factory that registers a subscriber."""

import logging
from abc import abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _derive_element_class
from protean.utils.container import Element, OptionsMixin

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class Subscriber(Element, OptionsMixin):
    """Base class for subscribers, which consume messages from an external broker.

    A subscriber is an anti-corruption layer at the domain boundary. It listens
    to a named broker stream and receives raw ``dict`` payloads instead of typed
    domain events. A subclass implements ``__call__`` to translate each payload
    into domain operations.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other subscribers. A class statement does not register it in a domain. |
    | ``broker`` | ``str`` | ``"default"`` | The broker to consume from, by its name in the broker config. |
    | ``stream`` | ``str`` | Required | The external stream or topic to subscribe to. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this subscriber. |
    | ``idempotent`` | ``bool`` | ``False`` | Records a delivery marker per message, so a redelivered message is applied once. The payload must carry ``metadata.headers.id``, text of up to 255 characters, or ``InsufficientDataError`` is raised and ``__call__`` does not run. |
    | ``database`` | ``str`` | ``"default"`` | The ``[databases.*]`` entry that stores the delivery markers. ``domain.init()`` raises ``ConfigurationError`` when it is not configured or has ``managed = false``. Protean ignores it when ``idempotent`` is ``False``. |
    """

    element_type = DomainObjects.SUBSCRIBER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            broker: str = "default",
            stream: str | None = None,
            suppress_checks: tuple[str, ...] = (),
            idempotent: bool = False,
            database: str = "default",
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is Subscriber:
            raise NotSupportedError("Subscriber cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("broker", "default"),
        ("stream", None),
        ("suppress_checks", ()),
        # With ``idempotent`` set, Protean writes the delivery marker to
        # ``database`` in the same unit of work as the subscriber's writes
        # (ADR-0017).
        ("idempotent", False),
        ("database", "default"),
    ]

    _renamed_options: ClassVar[Mapping[str, str]] = {"provider": "database"}

    @abstractmethod
    def __call__(self, payload: dict[str, Any]) -> None:
        """Translate one payload from the broker stream into domain operations."""

    @classmethod
    def handle_error(cls, exc: Exception, message: dict[str, Any]) -> None:
        """Run custom error handling after a broker message fails to process.

        The engine logs the failure, calls this method, and then moves on to
        the next message. The default does nothing. Override it to log more
        detail or to clean up. The engine logs an exception raised here and
        does not propagate it, so it does not stop the engine.

        Args:
            exc: The exception raised by ``__call__``. For an idempotent
                subscriber, it can also be the ``InsufficientDataError`` raised
                before the call when the payload's id is unusable.
            message: The payload being processed when the exception occurred.
        """


def subscriber_factory[T: OptionsMixin](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build a subscriber class from ``element_cls`` and its options."""
    element_cls = _derive_element_class(element_cls, Subscriber, **opts)

    if not element_cls.meta_.stream:
        raise IncorrectUsageError(
            f"Subscriber `{element_cls.__name__}` needs to be associated with a stream"
        )

    if not element_cls.meta_.broker:
        raise IncorrectUsageError(
            f"Subscriber `{element_cls.__name__}` needs to be associated with a Broker"
        )

    return element_cls

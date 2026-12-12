"""The event base class and the factory that registers an event."""

import logging
from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar, cast

from pydantic import ValidationError as PydanticValidationError
from typing_extensions import override

from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields.resolved import validation_error_from_pydantic
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
    _ensure_template_dict,
    fqn,
)
from protean.utils.eventing import (
    BaseMessageType,
    DomainMeta,
    MessageHeaders,
    Metadata,
    _assemble_message_metadata,
    _resolve_message_lineage,
)
from protean.utils.globals import _domain_now, g
from protean.utils.telemetry import inject_traceparent_from_context

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class BaseEvent(BaseMessageType):
    """Base class for domain events, the immutable facts of state changes in the domain.

    Name events in the past tense (``OrderPlaced``, ``CustomerRegistered``).
    An event carries metadata for tracing: correlation ID, causation ID and
    stream position.

    Fields are declared with Python type annotations and optional ``Field``
    constraints. See the events guide.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``part_of`` | ``type`` or ``str`` | ``None`` | The aggregate or process manager that raises this event, as the class or its name. Required unless ``abstract`` is ``True``. |
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other events, and creating an instance raises ``NotSupportedError``. |
    | ``published`` | ``bool`` | ``False`` | Whether the event is part of the bounded context's published language, whose shape other contexts may depend on. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this event. |
    | ``version`` | ``int`` | ``None`` | The schema version, a positive integer that forms the ``vN`` suffix of the type string. ``None`` uses the ``__version__`` class attribute. ``__version__`` defaults to ``1``. Setting both raises ``IncorrectUsageError``. |
    | ``superseded_by`` | ``type`` or ``str`` | ``None`` | The event that replaces this one, as the class or its name. Raising a ``deprecated`` event emits a deprecation warning that names this replacement. |
    | ``lenient`` | ``bool`` | ``None`` | When ``True``, reading a stored event drops fields the class no longer has. When ``False``, such a field raises ``DeserializationError``. ``None`` uses the domain's ``lenient_deserialization`` config. |

    An aggregate method usually creates an event and passes it to
    ``self.raise_()``.

    Args:
        *args: Template dicts of field values, such as during reconstitution.
            A keyword argument overrides a template value.
        **kwargs: Field values for the event.

    Raises:
        ValidationError: A field value fails validation.

    Example::

        # Raised from an aggregate method
        self.raise_(OrderPlaced(order_id=self.id, amount=self.total))

        # A template dict and a keyword argument
        OrderPlaced({"order_id": "abc"}, amount=100)
    """

    element_type: ClassVar[str] = DomainObjects.EVENT

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            published: bool = False,
            suppress_checks: tuple[str, ...] = (),
            version: int | None = None,
            superseded_by: type | str | None = None,
            lenient: bool | None = None,
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseEvent:
            raise NotSupportedError("BaseEvent cannot be instantiated")
        return super().__new__(cls)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        incoming_metadata = kwargs.pop("_metadata", None)
        rebuild = bool(kwargs.pop("_rebuild", False))
        # -1 is also a value a caller passes (the stream must be empty), so
        # the keyword's presence decides whether a template may override it.
        expected_version_given = "_expected_version" in kwargs
        expected_version = kwargs.pop("_expected_version", -1)

        if args:
            merged: dict[str, Any] = {}
            for template in args:
                _ensure_template_dict(template)
                merged.update(template)
            merged.update(kwargs)
            kwargs = merged

        # A template dict can carry ``_metadata`` (``to_dict()`` includes it),
        # ``_expected_version`` and ``_version``. The explicit keyword
        # arguments take precedence over the template values. ``_version``
        # belongs to the aggregate and is not in the event schema, so the event
        # drops it.
        template_metadata = kwargs.pop("_metadata", None)
        if incoming_metadata is None:
            incoming_metadata = template_metadata
        kwargs.pop("_rebuild", None)
        template_expected_version = kwargs.pop("_expected_version", None)
        if not expected_version_given and template_expected_version is not None:
            expected_version = template_expected_version
        kwargs.pop("_version", None)

        try:
            super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e) from e

        # ``_expected_version`` is a plain attribute outside the event's fields.
        # It is set before ``_initialized`` makes the event immutable.
        object.__setattr__(self, "_expected_version", expected_version)

        self._build_metadata(incoming_metadata, rebuild=rebuild)

        object.__setattr__(self, "_initialized", True)

    @override
    def model_post_init(self, context: Any, /) -> None:
        if not hasattr(self.__class__, "__type__"):
            raise ConfigurationError(
                f"`{self.__class__.__name__}` should be registered with a domain"
            )

    def _build_metadata(
        self, incoming: Metadata | None, *, rebuild: bool = False
    ) -> None:
        headers = _event_headers(self.__class__.__type__, incoming)

        # ``raise_()`` sets ``sequence_id`` and ``asynchronous`` on the incoming
        # domain metadata, and the event keeps them.
        existing_domain = (
            incoming.domain if incoming and hasattr(incoming, "domain") else None
        )

        origin_stream, correlation_id, causation_id = _resolve_message_lineage(
            existing_domain, _parent_event_lineage(), rebuild=rebuild
        )

        domain_meta = DomainMeta(
            kind="EVENT",
            fqn=fqn(self.__class__),
            origin_stream=origin_stream,
            version=self.__class__.__version__,  # Resolved at registration
            correlation_id=correlation_id,
            causation_id=causation_id,
            **_raised_domain_fields(existing_domain),
        )

        self._metadata = _assemble_message_metadata(
            incoming, headers, domain_meta, rebuild=rebuild
        )


def _parent_event_lineage() -> tuple[str | None, str | None, str | None]:
    """Return the lineage a new event takes from the message being handled, if any.

    The tuple is ``(origin_stream, correlation_id, causation_id)``.
    """
    origin_stream = None
    correlation_id = None
    causation_id = None
    if hasattr(g, "message_in_context"):
        msg_ctx = g.message_in_context
        if (
            msg_ctx.metadata.domain.kind == "COMMAND"
            and msg_ctx.metadata.domain.origin_stream is not None
        ):
            origin_stream = msg_ctx.metadata.domain.origin_stream
        if msg_ctx.metadata.domain:
            correlation_id = msg_ctx.metadata.domain.correlation_id
        if msg_ctx.metadata.headers:
            causation_id = msg_ctx.metadata.headers.id
    return origin_stream, correlation_id, causation_id


def _event_headers(type_: str, incoming: Metadata | None) -> MessageHeaders:
    if incoming and hasattr(incoming, "headers") and incoming.headers:
        return MessageHeaders(
            id=incoming.headers.id,
            time=incoming.headers.time,
            type=incoming.headers.type or type_,
            traceparent=incoming.headers.traceparent,
        )

    # Inject the current OTEL span context as traceparent so that
    # events raised during handler execution carry the trace forward.
    traceparent = inject_traceparent_from_context()
    return MessageHeaders(type=type_, time=_domain_now(), traceparent=traceparent)


def _raised_domain_fields(existing_domain: DomainMeta | None) -> dict[str, Any]:
    """Return the domain fields ``raise_()`` set, or their defaults."""
    return {
        "stream_category": existing_domain.stream_category
        if existing_domain and existing_domain.stream_category is not None
        else None,
        "sequence_id": existing_domain.sequence_id
        if existing_domain and existing_domain.sequence_id is not None
        else None,
        "asynchronous": existing_domain.asynchronous
        if existing_domain and hasattr(existing_domain, "asynchronous")
        else True,
    }


_T = TypeVar("_T")


def domain_event_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Build an event class from ``element_cls`` and the decorator options."""
    base_cls = BaseEvent

    element_cls = _derive_element_class(element_cls, base_cls, **opts)

    # ``_derive_element_class`` returns a ``BaseEvent`` subclass. The cast
    # shows ``meta_`` to the type checkers. The function returns
    # ``element_cls`` to keep the ``_T`` return type.
    event_cls = cast("type[BaseEvent]", element_cls)

    if not event_cls.meta_.part_of and not event_cls.meta_.abstract:
        raise IncorrectUsageError(
            f"Event `{event_cls.__name__}` needs to be associated with an "
            f"aggregate or a stream. Give it `part_of`, or map an event from "
            f"another system with `domain.register_external_event()`."
        )

    _check_part_of_kind(event_cls)

    if not isinstance(event_cls.meta_.published, bool):
        raise IncorrectUsageError(
            f"Event `{event_cls.__name__}` has invalid `published` option "
            f"`{event_cls.meta_.published}`. Must be True or False."
        )

    return element_cls

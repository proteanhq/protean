"""The command base class and the factory that registers a command."""

from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar, cast

from pydantic import ValidationError as PydanticValidationError
from typing_extensions import override

from protean._deprecation import external_stacklevel, warn_from_registry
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

if TYPE_CHECKING:
    from protean.domain import Domain

# Options a command inherited from ``BaseMessageType`` and never acted on.
# ``command_factory`` warns and drops each one until its removal version, and
# then raises ``IncorrectUsageError`` naming the option.
_DEPRECATED_COMMAND_OPTIONS: tuple[str, ...] = ("published",)


class BaseCommand(BaseMessageType):
    """Base class for commands, immutable messages that ask an aggregate to change its state.

    Name a command with an imperative verb (``PlaceOrder``, ``RegisterUser``).
    A command handler processes it. Declare fields with type annotations and
    optional ``Field`` constraints. A command carries tracing metadata:
    correlation ID, causation ID and origin stream.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``part_of`` | ``type`` or ``str`` | ``None`` | The aggregate or process manager this command targets, as the class or its name. Required unless ``abstract`` is ``True``. |
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other commands, and creating an instance raises ``NotSupportedError``. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this command. |
    | ``version`` | ``int`` | ``None`` | The schema version, a positive integer that forms the ``vN`` suffix of the type string. ``None`` uses the ``__version__`` class attribute. ``__version__`` defaults to ``1``. Setting both raises ``IncorrectUsageError``. |
    | ``superseded_by`` | ``type`` or ``str`` | ``None`` | The command that replaces this one, as the class or its name. Registration checks the value's type. Nothing else reads it on a command. |
    | ``lenient`` | ``bool`` | ``None`` | When ``True``, reading a stored command drops fields the class no longer has. When ``False``, such a field raises ``DeserializationError``. ``None`` uses the domain's ``lenient_deserialization`` config. |

    Args:
        *args: Template dicts of field values. Keyword arguments take
            precedence over template values.
        **kwargs: Field values for the command.

    Raises:
        ValidationError: When a field value fails validation.

    Example::

        PlaceOrder(order_id="abc", amount=100)
        PlaceOrder({"order_id": "abc"}, amount=100)
    """

    element_type: ClassVar[str] = DomainObjects.COMMAND

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
            version: int | None = None,
            superseded_by: type | str | None = None,
            lenient: bool | None = None,
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    # Commands take no part in the published language, so ``published`` is not
    # a command option. An option added to ``BaseMessageType`` later carries
    # over to commands. ``is_fact_event`` stays in the list as a
    # framework-internal option. ``_derive_element_class`` rejects it when a
    # user passes it.
    _default_options: ClassVar[list[tuple[str, Any]]] = [
        (name, default)
        for (name, default) in BaseMessageType._default_options
        if name not in _DEPRECATED_COMMAND_OPTIONS
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseCommand:
            raise NotSupportedError("BaseCommand cannot be instantiated")
        return super().__new__(cls)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        incoming_metadata = kwargs.pop("_metadata", None)
        rebuild = bool(kwargs.pop("_rebuild", False))

        if args:
            merged: dict[str, Any] = {}
            for template in args:
                _ensure_template_dict(template)
                merged.update(template)
            merged.update(kwargs)
            kwargs = merged

        # A template dict, such as the output of ``to_dict()``, can carry
        # ``_metadata`` and ``_version``. An explicit ``_metadata`` keyword wins
        # over the template value. ``_version`` is an aggregate field outside
        # the command schema, so it is dropped.
        template_metadata = kwargs.pop("_metadata", None)
        if incoming_metadata is None:
            incoming_metadata = template_metadata
        kwargs.pop("_rebuild", None)
        kwargs.pop("_version", None)

        try:
            super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e) from e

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
        version = (
            self.__class__.__version__ if hasattr(self.__class__, "__version__") else 1
        )

        headers = _command_headers(self.__class__.__type__, incoming)

        # Metadata from ``_enrich_command()`` carries ``sequence_id``,
        # ``asynchronous`` and ``priority``. The new metadata keeps these values.
        existing_domain = (
            incoming.domain if incoming and hasattr(incoming, "domain") else None
        )

        origin_stream, correlation_id, causation_id = _resolve_message_lineage(
            existing_domain, _parent_command_lineage(), rebuild=rebuild
        )

        domain_meta = DomainMeta(
            kind="COMMAND",
            fqn=fqn(self.__class__),
            origin_stream=origin_stream,
            version=version,
            correlation_id=correlation_id,
            causation_id=causation_id,
            **_enriched_domain_fields(existing_domain),
        )

        self._metadata = _assemble_message_metadata(
            incoming, headers, domain_meta, rebuild=rebuild
        )


def _parent_command_lineage() -> tuple[str | None, str | None, str | None]:
    """Return the origin stream, correlation ID and causation ID from the message in context.

    The causation ID is that message's ID. The origin stream is set only when
    that message is an event. Each value is None when no message is in context.
    """
    origin_stream = None
    correlation_id = None
    causation_id = None
    if hasattr(g, "message_in_context"):
        msg_ctx = g.message_in_context
        if msg_ctx.metadata.domain.kind == "EVENT":
            origin_stream = msg_ctx.metadata.headers.stream
        if msg_ctx.metadata.domain:
            correlation_id = msg_ctx.metadata.domain.correlation_id
        if msg_ctx.metadata.headers:
            causation_id = msg_ctx.metadata.headers.id
    return origin_stream, correlation_id, causation_id


def _command_headers(type_: str, incoming: Metadata | None) -> MessageHeaders:
    """Return headers of type ``type_`` for a new command.

    The incoming headers are kept when they carry a type, an ID or a
    traceparent. A missing type is then set to ``type_``. Otherwise the
    headers are new.
    """
    if not (
        incoming
        and hasattr(incoming, "headers")
        and incoming.headers
        and (
            incoming.headers.type or incoming.headers.id or incoming.headers.traceparent
        )
    ):
        return MessageHeaders(type=type_, time=_domain_now())

    headers = incoming.headers
    if not headers.type:
        headers = MessageHeaders(
            id=headers.id,
            time=headers.time or _domain_now(),
            type=type_,
            stream=headers.stream,
            traceparent=headers.traceparent,
            idempotency_key=headers.idempotency_key,
            deadline=headers.deadline,
        )
    return headers


def _enriched_domain_fields(existing_domain: DomainMeta | None) -> dict[str, Any]:
    """Return the domain fields `_enrich_command()` set, or their defaults."""
    if existing_domain is None:
        return {"sequence_id": None, "asynchronous": True, "priority": 0}
    return {
        "sequence_id": getattr(existing_domain, "sequence_id", None),
        "asynchronous": getattr(existing_domain, "asynchronous", True),
        "priority": existing_domain.priority,
    }


_T = TypeVar("_T")


def command_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Build a command class from ``element_cls`` and the decorator options.

    A deprecated option in ``opts`` raises a deprecation warning and is dropped.
    """
    base_cls = BaseCommand

    # ``_derive_element_class`` raises ``ConfigurationError`` for an option
    # missing from ``BaseCommand._default_options``. This loop runs first, so
    # a deprecated option gets its warning.
    # ``@domain.command`` and ``domain.register()`` both call this factory.
    deprecated_used: list[str] = []
    for opt in _DEPRECATED_COMMAND_OPTIONS:
        if opt in opts:
            warn_from_registry(
                "command_published_option",
                f"The `{opt}` option on a command",
                stacklevel=external_stacklevel(),
            )
            opts.pop(opt)
            deprecated_used.append(opt)

    element_cls = _derive_element_class(element_cls, base_cls, **opts)

    # ``protean check`` reads this attribute to report a ``DEPRECATED_OPTION``
    # diagnostic, because the warning leaves nothing on ``meta_``. The
    # assignment runs even for an empty tuple, so it replaces a stale value from
    # an earlier registration of the same class or from a base command class.
    element_cls._deprecated_options = tuple(deprecated_used)  # type: ignore[attr-defined]

    # The cast exposes ``meta_`` to type checkers. The function returns
    # ``element_cls`` to keep the unbounded ``_T`` return type.
    command_cls = cast("type[BaseCommand]", element_cls)

    if not command_cls.meta_.part_of and not command_cls.meta_.abstract:
        raise IncorrectUsageError(
            f"Command `{command_cls.__name__}` needs to be associated with an aggregate or a stream"
        )

    _check_part_of_kind(command_cls)

    return element_cls

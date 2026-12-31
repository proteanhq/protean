"""Build, convert and serialize the messages that carry commands and events."""

import contextlib
import hashlib
import inspect
import json
import logging
from collections.abc import Container, Mapping
from datetime import UTC, datetime
from enum import Enum
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    NoReturn,
    Self,
    Union,
    cast,
    override,
)
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, PrivateAttr

from protean.core.value_object import BaseValueObject, ReadOnlyFields
from protean.exceptions import (
    ConfigurationError,
    DeserializationError,
    IncorrectUsageError,
    InvalidDataError,
    NotSupportedError,
)
from protean.fields.base import FieldBase
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    check_computed_methods,
    computed_fields,
    refuse_computed_assignment,
    refuse_computed_methods,
    refuse_computed_value_objects,
)
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.embedded import _DescriptorRefusesDict
from protean.fields.legal_types import refuse_association_field
from protean.fields.resolved import ResolvedField
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    adopt_mixin_declarations,
    check_annotations_beside,
    field,
    rebuilding,
    refuse_field_call_on_descriptor,
    refuse_frozen,
    refuse_reserved_field_name,
    refuse_save_time_role,
    refuse_transitions,
    resolve_fieldspecs,
)
from protean.utils import DomainObjects, _reject_invariants
from protean.utils.class_form import check_held
from protean.utils.container import Element, OptionsMixin
from protean.utils.element_metaclass import ElementModelMetaclass
from protean.utils.from_dict import build_from_dict, rebuild_input
from protean.utils.globals import _domain_now, current_domain
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    _field_value,
    fields,
)

if TYPE_CHECKING:
    from protean.core.command import BaseCommand
    from protean.core.event import BaseEvent

logger = logging.getLogger(__name__)


def ensure_utc(value: datetime) -> datetime:
    """Return *value* in UTC.

    A naive datetime is taken to be UTC already. An aware datetime is converted to
    UTC and keeps its instant. Stored and logged deadlines then share one timezone.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class MessageType(Enum):
    """The kind of a message."""

    EVENT = "EVENT"
    COMMAND = "COMMAND"
    READ_POSITION = "READ_POSITION"


class MessageEnvelope(BaseValueObject):
    """The integrity checksum and format version of a message."""

    specversion: str = "1.0"
    checksum: str | None = None

    @classmethod
    def build(cls, payload: dict[str, Any]) -> "MessageEnvelope":
        """Return an envelope with the checksum of *payload*."""
        return cls(checksum=cls.compute_checksum(payload))

    @classmethod
    def compute_checksum(cls, payload: dict[str, Any]) -> str:
        """Return the SHA-256 checksum of *payload* as sorted, compact JSON."""
        json_data = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(json_data.encode("utf-8")).hexdigest()


class TraceParent(BaseValueObject):
    """The W3C trace context of a message, compatible with OpenTelemetry.

    The ``traceparent`` header format is ``00-<trace_id>-<parent_id>-<trace_flags>``.
    """

    trace_id: str
    parent_id: str
    sampled: bool = False

    @classmethod
    def build(cls, traceparent: str) -> "TraceParent | None":
        """Parse a ``traceparent`` header, or log the error and return None."""
        if not isinstance(traceparent, str):
            logger.error(f"Traceparent is not a string: {traceparent!r}")
            return None
        try:
            parts = traceparent.split("-")
            if len(parts) != 4:
                raise ValueError("Traceparent must have 4 parts separated by hyphens")

            version, trace_id, parent_id, trace_flags = parts

            # The current W3C spec defines only version ``00``.
            if version != "00":
                raise ValueError(f"Unsupported traceparent version: {version}")

            # ``trace_flags`` is an 8-bit field, and only the low bit (0x01) is the
            # W3C sampled flag. OpenTelemetry 1.43 and later also set 0x02
            # (RANDOM_TRACE_ID). A string compare would read ``03`` as unsampled, so
            # the code masks the low bit.
            sampled = bool(int(trace_flags, 16) & 0x01)
            return cls(trace_id=trace_id, parent_id=parent_id, sampled=sampled)
        except ValueError as e:
            logger.error(f"Error parsing traceparent: {e}")
            logger.error(f"Provided traceparent: {traceparent}")
            return None

    def to_w3c(self) -> str:
        """Return the trace context as a W3C ``traceparent`` header."""
        return f"00-{self.trace_id}-{self.parent_id}-{'01' if self.sampled else '00'}"

    @property
    def correlation_id(self) -> str:
        """The trace id, which serves as the correlation id."""
        return self.trace_id

    @property
    def causation_id(self) -> str:
        """The parent id, which serves as the causation id."""
        return self.parent_id


class MessageHeaders(BaseValueObject):
    """The transport headers of a message.

    A process manager stores its state in transition events. Some attributes
    differ on a transition event.

    Attributes:
        id: The unique identifier of the message. The ID of an event is its
            ``stream`` and its ``sequence_id`` joined by a hyphen, such as
            ``auth::user-1234-0.1``. The ID of a command is a UUID4.
        time: The time the message was created, in UTC. ``to_dict()`` writes it in
            ISO 8601 format. It is ``None`` on a transition event.
        type: The type of the message. A class of the domain has the type
            ``<DomainName>.<ClassName>.v<version>``, such as
            ``Shipping.OrderShipped.v1``. A class mapped with
            ``domain.register_external_event()`` has the string given in that call.
        stream: The stream that holds the message. An event of the ``User``
            aggregate with identity ``1234`` in the ``Auth`` domain goes to
            ``auth::user-1234``, its fact event to ``auth::user-fact-1234``, and
            a command to ``auth::user:command-1234``. A command with no identifier
            field gets a new UUID4 in place of the identity. The domain name is
            normalized, such as ``my_shop`` for ``My Shop``.
        traceparent: The W3C Trace Context of the request that led to the message.
            Protean takes it from the current OpenTelemetry span. It is ``None``
            when no trace is active, and on a transition event. A tracing backend
            uses it to connect the processing that started from one request.
        idempotency_key: The key a caller gives a command for deduplication.
        deadline: The absolute UTC time after which a command must not run.
            A command issued while another command is handled inherits its
            deadline, unless the caller sets one. An event carries no deadline, so
            a command that an event handler issues inherits none.
    """

    id: str | None = None
    time: datetime | None = None
    type: str | None = None
    stream: str | None = None
    traceparent: TraceParent | None = None
    idempotency_key: str | None = None
    deadline: datetime | None = None

    @classmethod
    def build(cls, **kwargs: Any) -> "MessageHeaders":
        """Return headers built from *kwargs*, parsing a ``traceparent`` string."""
        headers = kwargs.copy()
        if "traceparent" in headers and isinstance(headers["traceparent"], str):
            headers["traceparent"] = TraceParent.build(headers["traceparent"])
        return cls(**headers)

    def is_expired(self, now: datetime | None = None) -> bool:
        """Return ``True`` when a deadline is set and has already passed.

        Args:
            now: Reference time to compare against. Defaults to the active
                domain's clock (``current_domain.clock``) when a domain context
                is active, or the real current UTC time otherwise, so the method
                stays usable in a plain script. Naive deadlines are treated as
                UTC.
        """
        if self.deadline is None:
            return False

        reference = ensure_utc(now) if now else _domain_now()
        return reference > ensure_utc(self.deadline)


def new_correlation_id() -> str:
    """Return a new correlation id, a UUID4 hex string with no dashes.

    ``domain.process()`` uses it when it finds no correlation id for a command.
    """
    return uuid4().hex


class DomainMeta(BaseValueObject):
    """The domain context of a message: its class, stream and causal chain.

    A process manager stores its state in transition events. Some attributes
    differ on a transition event.

    Attributes:
        fqn: The fully qualified name of the message class. Protean finds the class
            of a stored message by the ``type`` header instead.
        kind: ``"EVENT"`` or ``"COMMAND"``. While a subscriber handles a message from
            a broker, the message in context has ``"BROKER_MESSAGE"``.
            A record of a subscription's read position, failed messages or recovery
            checkpoint has ``"READ_POSITION"``.
        origin_stream: The stream of the event whose handler issued the command. An
            event raised while that command is handled carries the same value.
            On a ``"READ_POSITION"`` record, it is the stream category of the
            subscription. Otherwise it is ``None``. Use it to find the aggregate
            whose event led to this message.
        stream_category: The stream category of the message, with the domain name,
            such as ``auth::user``.
        version: The version of the message class. A class sets its own version
            with the ``__version__`` attribute or the ``version`` class keyword.
        sequence_id: The place of the event in its aggregate. On an event-sourced
            aggregate, it is the position of the event in its stream, such as
            ``"3"``. A fact event of that aggregate carries the aggregate version,
            which can differ from the position in the fact event stream. On any
            other aggregate, it is the aggregate version that the next save stores
            and the number of the event within that save, such as ``"3.2"`` for the
            second event. On a transition event, it is the version of the process
            manager. It is ``None`` on a command.
        asynchronous: Whether the Protean server handles the message later. An
            event that an aggregate raises takes it from the domain's
            ``event_processing`` config. When it is ``False`` on that event, the
            handlers run in the process that saved the aggregate. A transition
            event has ``True`` under either setting.
        expected_version: The stream version expected when the message is written.
        priority: The processing priority of a command. The engine rebuilds the
            ``processing_priority()`` context from it when it handles the command
            asynchronously.
        correlation_id: The ID of the causal chain. A new event copies the ID of the
            message being handled, and has ``None`` when no message is handled.
            ``domain.process()`` gives a command the first ID it finds: its
            ``correlation_id`` argument, the ID of the message being handled, or the
            ID that ``DomainContextMiddleware`` set for the HTTP request. When it
            finds none, it generates a UUID4 hex.
        causation_id: The message ID (``headers.id``) of the message that directly
            caused this one, such as ``testdomain::order-abc123-3``. It is ``None``
            for the first message in a chain.
    """

    fqn: str | None = None
    kind: str | None = None
    origin_stream: str | None = None
    stream_category: str | None = None
    version: int = 1
    sequence_id: str | None = None
    asynchronous: bool = True
    expected_version: int | None = None
    priority: int = 0
    correlation_id: str | None = None
    causation_id: str | None = None


class EventStoreMeta(BaseValueObject):
    """The positions of a stored message in the event store."""

    # The position in the whole store, which may have gaps.
    global_position: int | None = None

    # The position in its stream, with no gaps until
    # `protean eventstore prune` deletes from it.
    position: int | None = None


class Metadata(BaseValueObject):
    """All the metadata of a command or event.

    ``event_store`` is set after persistence. Message enrichers fill ``extensions``.
    An application registers them with ``domain.register_event_enricher()`` or
    ``domain.register_command_enricher()``. Protean persists ``extensions`` with the
    rest of the metadata. The map survives a serialization round trip.
    """

    headers: MessageHeaders
    envelope: MessageEnvelope | None = field(default_factory=MessageEnvelope)
    domain: DomainMeta | None = None
    event_store: EventStoreMeta | None = None
    extensions: dict[str, Any] = field(default_factory=dict)


def _resolve_message_lineage(
    existing_domain: DomainMeta | None,
    parent: tuple[str | None, str | None, str | None],
    *,
    rebuild: bool,
) -> tuple[str | None, str | None, str | None]:
    """Return a message's ``(origin_stream, correlation_id, causation_id)``.

    ``parent`` holds the values read from the message being handled now. On a
    rebuild, the stored values in ``existing_domain`` win, including ``None``,
    because the message being handled now did not cause the stored one.
    Otherwise a stored correlation or causation ID wins only when it is set.
    """
    if rebuild and existing_domain:
        return (
            existing_domain.origin_stream,
            existing_domain.correlation_id,
            existing_domain.causation_id,
        )

    origin_stream, correlation_id, causation_id = parent
    if existing_domain and existing_domain.correlation_id:
        correlation_id = existing_domain.correlation_id
    if existing_domain and existing_domain.causation_id:
        causation_id = existing_domain.causation_id
    return origin_stream, correlation_id, causation_id


def _assemble_message_metadata(
    incoming: Metadata | None,
    headers: MessageHeaders,
    domain_meta: DomainMeta,
    *,
    rebuild: bool,
) -> Metadata:
    """Combine new headers and domain metadata with what ``incoming`` carries.

    Keeps the incoming header stream, envelope and extensions. Keeps the
    incoming store positions only on a rebuild.
    """
    existing_envelope = (
        incoming.envelope if incoming and hasattr(incoming, "envelope") else None
    )

    existing_stream = None
    if (
        incoming
        and hasattr(incoming, "headers")
        and incoming.headers
        and hasattr(incoming.headers, "stream")
    ):
        existing_stream = incoming.headers.stream

    if existing_stream:
        headers = headers.replace(stream=existing_stream)

    metadata_kwargs: dict[str, Any] = {"headers": headers, "domain": domain_meta}
    if existing_envelope is not None:
        metadata_kwargs["envelope"] = existing_envelope
    # Message enrichers write to ``extensions``. Lenient deserialization also records
    # dropped fields in it.
    if incoming and hasattr(incoming, "extensions") and incoming.extensions:
        metadata_kwargs["extensions"] = incoming.extensions
    # Keep the store positions of a message read back from the store, so
    # a handler can see where it sits in its stream and in the store. A
    # new message built from another's metadata was never stored, so it
    # takes no positions.
    if rebuild and incoming and getattr(incoming, "event_store", None) is not None:
        metadata_kwargs["event_store"] = incoming.event_store
    return Metadata(**metadata_kwargs)


def _validate_version(value: Any, descriptor: str) -> None:
    """Raise ``IncorrectUsageError`` unless ``value`` is a positive integer.

    ``bool`` is a subclass of ``int`` but is never a valid version, so it is
    rejected explicitly. ``descriptor`` names the source in the error message
    (e.g. ``` `OrderPlaced.__version__` ```).
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise IncorrectUsageError(
            f"{descriptor} must be a positive integer, got `{value!r}`"
        )


def _annotate_value_object_fields(
    own_annots: dict[str, Any],
    candidates: dict[str, Any],
    namespace: Mapping[str, Any],
) -> dict[str, None]:
    defaults_to_set: dict[str, None] = {}
    for name, value in candidates.items():
        if not isinstance(value, ValueObjectField):
            continue
        refuse_field_call_on_descriptor(name, value, namespace.get(name))
        vo_cls = cast(Any, value.value_object_cls)
        refuses_dict = _DescriptorRefusesDict()
        if value.required:
            own_annots[name] = Annotated[vo_cls, refuses_dict]
        else:
            own_annots[name] = Annotated[vo_cls | None, refuses_dict]
            defaults_to_set[name] = None
    return defaults_to_set


_MESSAGE_IMMUTABLE = (
    "Event/Command Objects are immutable and cannot be modified once created"
)


def _message_kind(cls: type) -> str:
    """Return ``EVENT`` or ``COMMAND``, or ``""`` when ``cls`` is neither."""
    kinds = (vars(base).get("element_type") for base in cls.__mro__)
    return next((kind for kind in kinds if isinstance(kind, DomainObjects)), "")


class BaseMessageType(
    Element, ReadOnlyFields, OptionsMixin, metaclass=ElementModelMetaclass
):
    """Base class of commands and events.

    A subclass declares its fields with Python type annotations and optional
    ``Field`` constraints.
    """

    element_type: ClassVar[str] = ""
    _immutable_message: ClassVar[str] = _MESSAGE_IMMUTABLE
    # The underscore keys ``to_dict()`` writes, which rebuild mode takes back.
    _rebuild_keys: ClassVar[Mapping[str, type]] = {"_metadata": Metadata}

    if TYPE_CHECKING:
        # ``BaseMessageType.__init_subclass__`` sets this on each subclass. The
        # declaration here is for static type checkers.
        __version__: ClassVar[int]
        # True when the subclass declares ``__version__`` itself.
        # ``__init_subclass__`` records the flag before it sets the default.
        # ``_resolve_declared_version`` then rejects a ``version=`` option on such
        # a class.
        _version_is_explicit: ClassVar[bool]
        # ``protean.domain.type_manager`` and ``handler_setup`` set this type string at
        # registration.
        __type__: ClassVar[str]

    model_config = ConfigDict(
        extra="forbid",
        validate_default=True,
        ignored_types=(
            FieldSpec,
            _FieldDeclaration,
            FieldBase,
            computed,
            str,
            int,
            float,
            bool,
            list,
            dict,
            tuple,
            set,
            type,
        ),
    )

    _metadata: Any = PrivateAttr(default=None)

    # Users may not set ``is_fact_event``. Fact-event generation sets it. The default
    # in ``_default_options`` sets ``meta_.is_fact_event`` on every event.
    # ``derive_element_class`` rejects the option in user input.
    _internal_options: ClassVar[frozenset[str]] = frozenset({"is_fact_event"})

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("aggregate_cluster", None),
        ("part_of", None),
        ("is_fact_event", False),
        ("published", False),
        ("suppress_checks", ()),
        ("version", None),
        # An Event class or a name string that replaces a deprecated event. Every
        # element has the ``deprecated`` option itself.
        ("superseded_by", None),
        # True or False sets lenient deserialization for this class. None uses the
        # domain's ``lenient_deserialization`` config key.
        ("lenient", None),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        # Refusing here, not in ``__init__``, also covers ``model_construct``,
        # which skips ``__init__``. Registration reads ``abstract`` by
        # truthiness, so this check must too.
        if cls.meta_.abstract:
            raise NotSupportedError(
                f"{cls.__name__} class has been marked abstract"
                " and cannot be instantiated"
            )
        check_held(cls)
        return super().__new__(cls)

    @override
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        refuse_reserved_field_name(cls)

        # ``_version_is_explicit`` must read the class namespace before
        # ``_resolve_declared_version`` writes ``__version__`` into it. Otherwise
        # registration would take the resolved value for an explicit attribute and
        # reject the class.
        cls._version_is_explicit = "__version__" in cls.__dict__
        if cls._version_is_explicit:
            _validate_version(cls.__version__, f"`{cls.__name__}.__version__`")
        elif not hasattr(cls, "__version__"):
            cls.__version__ = 1

        # ``meta_`` already holds the class keywords, so a ``version=`` keyword
        # applies here, and a class no domain registers still carries it. The
        # class statement leaves ``version=`` unapplied on an abstract class.
        if not cls.meta_.abstract:
            cls._resolve_declared_version()

        _reject_invariants(cls, _message_kind(cls))
        # ``__pydantic_init_subclass__`` fills this in once Pydantic builds the fields.
        setattr(cls, _FIELDS, {})

        adopt_mixin_declarations(cls)
        if _message_kind(cls) == DomainObjects.EVENT:
            refuse_computed_methods(cls)
        check_computed_methods(cls)
        cls._convert_vo_descriptors()

        # ``_resolve_fieldspecs`` must run before Pydantic reads the annotations.
        cls._resolve_fieldspecs()

        cls.__validate_for_basic_field_types()

    @classmethod
    def _resolve_declared_version(cls) -> None:
        """Apply the ``version=`` option to ``__version__``.

        ``__init_subclass__`` calls this method for a class statement that is not
        abstract. Registration calls it again, after the decorator or ``register``
        options fill ``meta_``.

        Raises:
            IncorrectUsageError: When the class declares its version both ways, or
                the option is not a positive integer.
        """
        meta_version = getattr(cls.meta_, "version", None)
        if meta_version is None:
            return

        if getattr(cls, "_version_is_explicit", False):
            raise IncorrectUsageError(
                f"`{cls.__name__}` declares its version twice: both the "
                f"`version` option and a `__version__` class attribute are set. "
                f"Use one or the other."
            )

        _validate_version(meta_version, f"`{cls.__name__}` `version` option")
        cls.__version__ = meta_version

    @classmethod
    def _convert_vo_descriptors(cls) -> None:
        """Replace ``ValueObject`` descriptors with plain type annotations.

        Commands and events need no shadow fields. Their value objects serialize as
        nested dicts. ``email = ValueObject(Email)`` becomes the equivalent of
        ``email: Email | None = None``.
        """
        own_annots = inspect.get_annotations(cls)

        # Assignment form: ``email = ValueObject(Email)``.
        assigned = {
            name: value
            for name, value in vars(cls).items()
            if isinstance(value, ValueObjectField)
        }
        check_annotations_beside(cls, own_annots, assigned)
        defaults_to_set = _annotate_value_object_fields(own_annots, assigned, vars(cls))

        # Annotation form: ``email: ValueObject(Email)``.
        defaults_to_set.update(
            _annotate_value_object_fields(own_annots, dict(own_annots), vars(cls))
        )

        for name in assigned:
            with contextlib.suppress(AttributeError):
                delattr(cls, name)

        for name, default in defaults_to_set.items():
            setattr(cls, name, default)

        cls.__annotations__ = own_annots

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        resolve_fieldspecs(cls)
        kind = (
            "A command" if _message_kind(cls) == DomainObjects.COMMAND else "An event"
        )
        refuse_transitions(cls, kind)
        refuse_frozen(cls, kind)
        refuse_save_time_role(cls, kind)

    @classmethod
    def __validate_for_basic_field_types(cls) -> None:
        for field_name, field_obj in vars(cls).items():
            refuse_association_field(
                cls.__name__, _message_kind(cls), field_name, field_obj
            )

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)

        # Pydantic calls this hook after it fills ``model_fields``.
        fields_dict: dict[str, ResolvedField] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        fields_dict.update(computed_fields(cls))
        setattr(cls, _FIELDS, fields_dict)
        if _message_kind(cls) == DomainObjects.EVENT:
            refuse_computed_value_objects(cls)

        if not cls.meta_.abstract:
            cls.__track_id_field()

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
        """Build an instance from ``data`` through the constructor.

        Every field check and default fill runs as in the constructor. Each
        dict on a value object field, or in a list, set or dict of value
        objects, becomes an object of that value object class. A ``from_dict``
        that the nested class overrides runs in create mode only. ``data`` and
        the dicts inside it stay unchanged.

        Rebuild mode also takes ``init=False`` fields. It calls no ``auto``
        generator and fills no time field, so it raises when the identifier, a
        time field or an ``auto()`` field is absent. A time field that a fact
        event copies from an event-sourced aggregate stays unset. Any other
        absent field takes its default or the value of its factory, and a
        required field with neither raises.
        Stored ``_metadata`` keeps its message ID, time, correlation ID,
        causation ID and store positions, and takes the version of the class.
        Absent ``_metadata`` is built new, with the current time.

        Args:
            data: The field values, keyed by field name.
            rebuild: Whether ``data`` holds stored values, as ``to_dict()``
                returns them.

        Returns:
            The new instance.

        Raises:
            TypeError: ``data`` is not a dict.
            ValidationError: A value fails a check. Create mode also refuses a
                key that starts with an underscore or names an ``init=False``
                or ``@computed`` field. Rebuild mode refuses every underscore key but
                ``_metadata``, and an absent value that it does not generate. One error
                holds the failures of the whole tree. It leaves out the field
                checks of the outer class when code of that class, such as a
                validator, raises anything other than ``ValidationError`` on the
                incomplete values.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    @classmethod
    def _rebuild_from_values(cls, **values: Any) -> Self:
        """Build a copy of a live message from its values, ``init=False`` fields included.

        ``values`` can hold ``_metadata``, and for an event
        ``_expected_version``. ``from_dict`` refuses ``_expected_version``.

        Every element built during the call, such as an embedded value object,
        takes its ``init=False`` fields too.
        """
        with rebuilding():
            return cls(**values)

    def _live_values(self) -> dict[str, Any]:
        """Return the values that build an equal message.

        The new message shares no value of a field that has a converter with this
        one.
        """
        return rebuild_input(self)

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)
        if not getattr(self, "_initialized", False):
            super().__setattr__(name, value)
        else:
            raise IncorrectUsageError(_MESSAGE_IMMUTABLE)

    @classmethod
    def __track_id_field(cls) -> None:
        """When the class has an identifier field, record its name.

        The value of the identifier goes into a unique stream name.
        """
        id_field = next(
            (
                field
                for _, field in getattr(cls, _FIELDS, {}).items()
                if getattr(field, "identifier", False)
            ),
            None,
        )
        if id_field is not None:
            setattr(cls, _ID_FIELD_NAME, id_field.field_name)

    @property
    def payload(self) -> dict[str, Any]:
        """The field values of the message as a dict."""
        return {
            fname: shim.as_dict(_field_value(self, fname))
            for fname, shim in getattr(self, _FIELDS, {}).items()
        }

    @override
    def __eq__(self, other: object) -> bool:
        """Compare the class, the message id (``headers.id``) and the payload."""
        if type(other) is not type(self):
            return False
        self_id = (
            self._metadata.headers.id
            if self._metadata and self._metadata.headers
            else None
        )
        other_id = (
            other._metadata.headers.id
            if other._metadata and other._metadata.headers
            else None
        )
        if self_id != other_id:
            return False
        # Comparing the JSON text that ``__hash__`` hashes keeps equal messages
        # hashing equal. Dict equality would match ``1.0`` to ``1`` and ``-0.0``
        # to ``0.0``, which JSON writes differently.
        self_json = _payload_json(self.payload)
        other_json = _payload_json(other.payload)
        if self_json is None and other_json is None:
            # ``hash()`` raises on both, so dict equality breaks no hash
            # contract, and ``==`` must not raise.
            return self.payload == other.payload
        # When only one side encodes, only one side hashes, so they differ.
        return self_json == other_json

    @override
    def __hash__(self) -> int:
        """Hash the payload."""
        return hash(json.dumps(self.payload, sort_keys=True))

    def to_dict(self) -> dict[str, Any]:
        """Return the payload and the metadata as a dict."""
        result = self.payload.copy()
        if self._metadata:
            result["_metadata"] = self._metadata.to_dict()
        return result


def _payload_json(payload: dict[str, Any]) -> str | None:
    """Return the JSON text ``__hash__`` hashes, or None when JSON cannot encode it.

    JSON raises on an unknown type, or on an int past the int-to-str digit limit.
    """
    try:
        return json.dumps(payload, sort_keys=True)
    except (TypeError, ValueError):
        return None


class Message(Element, BaseModel, OptionsMixin):
    """A command or event as stored and transported, with its data and metadata."""

    model_config = ConfigDict(extra="forbid")

    data: dict[str, Any] = {}

    metadata: Metadata | None = None

    _default_options: ClassVar[list[tuple[str, Any]]] = []

    def to_dict(self) -> dict[str, Any]:
        """Return the data and the metadata as a dict."""
        result: dict[str, Any] = {"data": self.data}
        result["metadata"] = self.metadata.to_dict() if self.metadata else None
        return result

    def to_external_dict(self) -> dict[str, Any]:
        """Return the message as a dict for external consumers, without internal fields.

        The dict keeps all headers, the domain context and the user extensions. It
        drops ``domain.expected_version``, ``domain.asynchronous``,
        ``domain.priority``, the event store positions and ``envelope.checksum``.
        External consumers deduplicate on ``metadata.headers.id``.
        """
        result: dict[str, Any] = {"data": self.data}
        if self.metadata:
            meta_dict: dict[str, Any] = {}
            if self.metadata.headers:
                meta_dict["headers"] = self.metadata.headers.to_dict()
            if self.metadata.domain:
                domain_dict = self.metadata.domain.to_dict()
                for key in ("expected_version", "asynchronous", "priority"):
                    domain_dict.pop(key, None)
                meta_dict["domain"] = domain_dict
            meta_dict["envelope"] = {"specversion": "1.0"}
            if self.metadata.extensions:
                meta_dict["extensions"] = dict(self.metadata.extensions)
            result["metadata"] = meta_dict
        else:
            result["metadata"] = None
        return result

    @override
    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return False
        return self.to_dict() == other.to_dict()

    @override
    def __hash__(self) -> int:
        return hash(json.dumps(self.to_dict(), sort_keys=True))

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    @override
    def __str__(self) -> str:
        return "{} object ({})".format(
            self.__class__.__name__,
            f"{self.to_dict()}",
        )

    def __bool__(self) -> bool:
        return bool(self.data) or bool(self.metadata)

    @classmethod
    def _migrate_legacy_metadata(cls, metadata_dict: dict[str, Any]) -> None:
        """Reshape legacy flat metadata into nested headers, domain and envelope.

        The legacy format has flat keys, such as ``id``, ``fqn``, ``kind`` and
        ``timestamp``. It has no ``headers`` key. The method reshapes it in place, so
        the ``_build_*`` helpers and the ``Metadata`` constructor work unchanged.
        """
        if "fqn" not in metadata_dict or "headers" in metadata_dict:
            return

        metadata_dict["headers"] = {
            "id": metadata_dict.pop("id", None),
            "time": metadata_dict.pop("timestamp", None),
            "type": metadata_dict.pop("type", None),
            "stream": metadata_dict.pop("stream", None),
        }

        metadata_dict["domain"] = {
            "fqn": metadata_dict.pop("fqn", None),
            "kind": metadata_dict.pop("kind", None),
            "version": metadata_dict.pop("version", None),
            "sequence_id": metadata_dict.pop("sequence_id", None),
            "asynchronous": metadata_dict.pop("asynchronous", True),
            "origin_stream": metadata_dict.pop("origin_stream", None),
        }

        # The legacy ``payload_hash`` is not a SHA-256 checksum, so it is dropped.
        metadata_dict.pop("payload_hash", None)
        metadata_dict["envelope"] = {
            "specversion": "1.0",
            "checksum": None,
        }

    @classmethod
    def _normalize_version(cls, metadata_dict: dict[str, Any]) -> None:
        """Convert a legacy string version such as ``"v1"`` to an integer.

        *metadata_dict* gets a new ``domain`` mapping, and the old one stays as it is.
        """
        domain = metadata_dict.get("domain")
        if domain and isinstance(domain, Mapping):
            v = domain.get("version")
            if isinstance(v, str):
                metadata_dict["domain"] = {**domain, "version": int(v.lstrip("vV"))}

    @classmethod
    def _build_envelope(
        cls, metadata_dict: dict[str, Any], message: Mapping[str, Any]
    ) -> None:
        if "envelope" not in metadata_dict:
            envelope_data = message.get("envelope", {})
            specversion = envelope_data.get("specversion") or "1.0"
            metadata_dict["envelope"] = MessageEnvelope(
                specversion=specversion,
                checksum=envelope_data.get("checksum"),
            )

    @classmethod
    def _build_headers(
        cls, metadata_dict: dict[str, Any], message: Mapping[str, Any]
    ) -> None:
        """Add headers to *metadata_dict* when it has none.

        Each header falls back to the top-level key of *message*.
        """
        if "headers" not in metadata_dict:
            headers_data = message.get("headers", {})
            headers_kwargs = {
                "id": headers_data.get("id", message.get("id")),
                "time": headers_data.get("time", message.get("time")),
                "type": headers_data.get("type", message.get("type")),
                "stream": headers_data.get("stream", message.get("stream")),
                "idempotency_key": headers_data.get("idempotency_key", None),
                "deadline": headers_data.get("deadline", None),
            }

            traceparent_data = headers_data.get("traceparent")
            if traceparent_data:
                headers_kwargs["traceparent"] = TraceParent(**traceparent_data)

            metadata_dict["headers"] = MessageHeaders(**headers_kwargs)

    @classmethod
    def _build_event_store_meta(
        cls, metadata_dict: dict[str, Any], message: Mapping[str, Any]
    ) -> None:
        if "position" in message or "global_position" in message:
            metadata_dict["event_store"] = EventStoreMeta(
                position=message.get("position"),
                global_position=message.get("global_position"),
            )

    @classmethod
    def _validate_and_raise(cls, msg: "Message", message: Mapping[str, Any]) -> None:
        """Raise ``DeserializationError`` when the checksum of *msg* does not match."""
        assert msg.metadata is not None
        assert msg.metadata.envelope is not None
        if not msg.verify_integrity():
            message_id = cls._extract_message_id(msg, message)
            message_type = cls._extract_message_type(msg, message)

            raise DeserializationError(
                message_id=str(message_id),
                error="Message integrity validation failed - checksum mismatch",
                context={
                    "stored_checksum": msg.metadata.envelope.checksum,
                    "computed_checksum": MessageEnvelope.compute_checksum(msg.data),
                    "validation_requested": True,
                    "message_type": message_type,
                    "stream_name": cls._extract_stream_name(msg.metadata.to_dict()),
                },
            )

    @classmethod
    def _extract_message_id(cls, msg: "Message", message: Mapping[str, Any]) -> str:
        assert msg.metadata is not None
        if msg.metadata.headers and msg.metadata.headers.id:
            return msg.metadata.headers.id
        return str(message.get("id", "unknown"))

    @classmethod
    def _extract_message_type(cls, msg: "Message", message: Mapping[str, Any]) -> str:
        assert msg.metadata is not None
        if msg.metadata.headers and msg.metadata.headers.type:
            return msg.metadata.headers.type
        return str(message.get("type", "unknown"))

    @classmethod
    def _extract_stream_name(cls, metadata_dict: dict[str, Any]) -> str:
        return str(metadata_dict.get("headers", {}).get("stream", "unknown"))

    @classmethod
    def _handle_key_error(cls, e: KeyError, message: Mapping[str, Any]) -> NoReturn:
        """Raise the ``KeyError`` again as a ``DeserializationError`` with context."""
        headers_data = message.get("headers", {})
        message_id = headers_data.get("id") or message.get("id", "unknown")
        message_type = headers_data.get("type") or message.get("type", "unknown")
        missing_field = str(e).strip("'\"")

        context = {
            "missing_field": missing_field,
            "available_fields": list(message.keys())
            if isinstance(message, dict)
            else "not_available",
            "message_type": message_type,
            "stream_name": message.get("metadata", {})
            .get("headers", {})
            .get("stream", "unknown"),
            "original_exception_type": "KeyError",
        }

        raise DeserializationError(
            message_id=str(message_id),
            error=f"Missing required field '{missing_field}' in message data",
            context=context,
        ) from e

    @classmethod
    def deserialize(
        cls, message: Mapping[str, Any], validate: bool = True
    ) -> "Message":
        """Build a message from its dict form.

        The method accepts the legacy flat metadata format and string versions such
        as ``"v1"``. With *validate*, it checks the checksum when the envelope has
        one.

        Raises:
            DeserializationError: When a required key is missing, or the checksum
                does not match.
        """
        try:
            # The steps below change the metadata, and the caller can pass a
            # read-only mapping.
            metadata_dict = dict(message["metadata"])

            cls._migrate_legacy_metadata(metadata_dict)
            cls._normalize_version(metadata_dict)

            cls._build_envelope(metadata_dict, message)
            cls._build_headers(metadata_dict, message)
            cls._build_event_store_meta(metadata_dict, message)

            msg = Message(
                data=message["data"],
                metadata=build_from_dict(Metadata, metadata_dict, rebuild=True),
            )

            assert msg.metadata is not None
            if validate and msg.metadata.envelope and msg.metadata.envelope.checksum:
                cls._validate_and_raise(msg, message)

            return msg

        except KeyError as e:
            cls._handle_key_error(e, message)

    def verify_integrity(self) -> bool:
        """Return whether the stored checksum matches the checksum of the data.

        A message without a stored checksum returns False.
        """
        if (
            not self.metadata
            or not self.metadata.envelope
            or not self.metadata.envelope.checksum
        ):
            return False

        current_checksum = MessageEnvelope.compute_checksum(self.data)
        return current_checksum == self.metadata.envelope.checksum

    def _validate_message_kind(self) -> None:
        """Raise ``InvalidDataError`` unless the message is a command or an event."""
        assert self.metadata is not None
        assert self.metadata.domain is not None
        if self.metadata.domain.kind not in [
            MessageType.COMMAND.value,
            MessageType.EVENT.value,
        ]:
            raise InvalidDataError(
                {"kind": ["Message type is not supported for deserialization"]}
            )

    def _get_element_class(self) -> "type[BaseCommand | BaseEvent]":
        assert self.metadata is not None
        message_type = self.metadata.headers.type
        element_cls = (
            current_domain._events_and_commands.get(message_type)
            if message_type is not None
            else None
        )

        if element_cls is None:
            raise ConfigurationError(
                f"Message type {message_type} is not registered with the domain."
            )

        return element_cls

    def _build_error_context(self, exception: Exception) -> dict[str, Any]:
        """Return the message details that a ``DeserializationError`` reports."""
        assert self.metadata is not None
        envelope = getattr(self.metadata, "envelope", None)
        envelope_data = envelope.to_dict() if envelope else None

        message_type = (
            self.metadata.headers.type if self.metadata.headers else "unknown"
        )

        context = {
            "type": message_type,
            "stream_name": self._safe_get_attr(
                self.metadata, "headers.stream", "unknown"
            ),
            "metadata_kind": self._safe_get_attr(
                self.metadata, "domain.kind", "unknown"
            ),
            "metadata_type": self._safe_get_attr(
                self.metadata, "headers.type", "unknown"
            ),
            "position": self._safe_get_attr(
                self.metadata, "event_store.position", "unknown"
            ),
            "global_position": self._safe_get_attr(
                self.metadata, "event_store.global_position", "unknown"
            ),
            "original_exception_type": type(exception).__name__,
            "has_metadata": hasattr(self, "metadata"),
            "has_data": hasattr(self, "data"),
            "data_keys": list(self.data.keys())
            if hasattr(self, "data") and isinstance(self.data, dict)
            else "not_available",
            "envelope": envelope_data,
        }

        return context

    def _safe_get_attr(self, obj: Any, attr_path: str, default: str = "unknown") -> str:
        """Return the attribute at the dotted *attr_path* of *obj*, or *default*."""
        try:
            attrs = attr_path.split(".")
            result = obj
            for attr in attrs:
                result = getattr(result, attr, None)
                if result is None:
                    return default
            return cast(str, result) if result is not None else default
        except (AttributeError, TypeError):
            return default

    @staticmethod
    def _resolve_field_aliases(
        element_cls: type, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Move old payload keys onto the fields that name them in ``renamed_from``.

        The first stored alias moves onto the current field name when that name is
        absent. The method drops the other alias keys, so ``extra="forbid"`` does not
        reject them. The current name always wins when both are present. The method
        copies *data* only when it moves or drops an alias. Otherwise it returns the
        original dict.

        An alias that is itself a live field name is ignored. A field cannot be
        renamed from one that still exists. The value of a live field is never
        overwritten. The method checks presence against the working copy. Two fields
        that share an alias then cannot both claim the same key.
        """
        fields_map = fields(element_cls)
        live_names = fields_map.keys()
        resolved: dict[str, Any] | None = None
        for field_name, field_obj in fields_map.items():
            present = Message._present_aliases(
                field_obj, resolved if resolved is not None else data, live_names
            )
            if not present:
                continue
            if resolved is None:
                resolved = dict(data)
            Message._move_aliases_onto_field(resolved, field_name, present)
        return resolved if resolved is not None else data

    @staticmethod
    def _present_aliases(
        field_obj: Any, payload: dict[str, Any], live_names: Container[str]
    ) -> list[str]:
        aliases = getattr(field_obj, "renamed_from", None)
        if not aliases:
            return []
        return [
            alias for alias in aliases if alias in payload and alias not in live_names
        ]

    @staticmethod
    def _move_aliases_onto_field(
        resolved: dict[str, Any], field_name: str, present: list[str]
    ) -> None:
        if field_name not in resolved:
            resolved[field_name] = resolved.pop(present[0])
            present = present[1:]
        for alias in present:
            resolved.pop(alias, None)

    @staticmethod
    def _is_lenient(element_cls: type) -> bool:
        per_class = getattr(getattr(element_cls, "meta_", None), "lenient", None)
        if per_class is not None:
            return bool(per_class)
        return bool(current_domain.config.get("lenient_deserialization", False))

    @staticmethod
    def _drop_unknown_fields(
        element_cls: type, data: dict[str, Any]
    ) -> tuple[dict[str, Any], list[str]]:
        """Split *data* into the known fields and the sorted names of unknown fields.

        The original dict comes back unchanged when nothing is dropped.
        """
        known = fields(element_cls).keys()
        dropped = sorted(key for key in data if key not in known)
        if not dropped:
            return data, dropped
        kept = {key: value for key, value in data.items() if key in known}
        return kept, dropped

    def to_domain_object(self) -> Union["BaseEvent", "BaseCommand"]:
        """Convert the message back to its event or command.

        When the stored type matches no registered event or command, such as an
        older version, the domain's upcaster chain first converts the payload to the
        current schema.

        Raises:
            DeserializationError: When the conversion fails for any reason.
        """
        assert self.metadata is not None
        try:
            self._validate_message_kind()

            element_cls, data = self._resolve_element_class(self.metadata.headers.type)

            # Map old field names in the stored payload onto renamed fields, so
            # a payload written before a rename loads without an upcaster.
            data = self._resolve_field_aliases(element_cls, data)

            data, metadata = self._drop_fields_when_lenient(element_cls, data)

            return cast(
                "BaseEvent | BaseCommand",
                build_from_dict(
                    element_cls,
                    self._stored_values(element_cls, data, metadata),
                    rebuild=True,
                ),
            )

        # The caller gets every failure as a ``DeserializationError`` with context.
        except Exception as e:
            raise self._deserialization_error(e) from e

    @staticmethod
    def _stored_values(
        element_cls: type, data: dict[str, Any], metadata: "Metadata"
    ) -> dict[str, Any]:
        """Return the values that *element_cls* rebuilds from: *data* and *metadata*.

        Raises:
            InvalidDataError: *data* holds a ``_metadata`` key.
        """
        if "_metadata" in data:
            raise InvalidDataError(
                {"_metadata": ["A stored payload cannot hold the message metadata"]}
            )
        values = {**data, "_metadata": metadata}
        # ``build_from_dict`` refuses both version keys. The constructors of an
        # event and a command ignore ``_version``, and only the constructor of an
        # event takes ``_expected_version``, so a load drops the same keys.
        values.pop("_version", None)
        if _message_kind(element_cls) == DomainObjects.EVENT:
            values.pop("_expected_version", None)
        return values

    def _resolve_element_class(
        self, type_string: str | None
    ) -> tuple[type, dict[str, Any]]:
        """Return the registered class for *type_string* and the payload to build it.

        An unregistered type string, such as an older version, goes to the domain's
        upcaster chain. The chain finds the class and upcasts the payload.
        """
        element_cls = (
            current_domain._events_and_commands.get(type_string)
            if type_string is not None
            else None
        )
        if element_cls is not None:
            return element_cls, self.data

        upcaster_chain = current_domain._upcaster_chain
        upcast_cls = (
            upcaster_chain.resolve_event_class(type_string)
            if type_string is not None
            else None
        )

        if upcast_cls is None:
            raise ConfigurationError(
                f"Message type {type_string} is not registered with the domain."
            )

        # A type string looks like ``DomainName.EventName.v1``.
        assert type_string is not None
        base_type, _, version_str = type_string.rpartition(".")
        from_version = int(version_str.lstrip("v"))
        return upcast_cls, upcaster_chain.upcast(base_type, from_version, self.data)

    def _drop_fields_when_lenient(
        self, element_cls: type, data: dict[str, Any]
    ) -> tuple[dict[str, Any], "Metadata"]:
        """Return the payload and metadata to build *element_cls* from.

        In lenient mode, fields no longer on the class are dropped and their
        names recorded on a copy of the metadata. Otherwise both are returned
        unchanged.
        """
        assert self.metadata is not None
        # This runs after alias resolution, so a renamed old key stays and is not
        # dropped as unknown.
        metadata = self.metadata
        if not self._is_lenient(element_cls):
            return data, metadata
        data, dropped = self._drop_unknown_fields(element_cls, data)
        if dropped:
            # The ``_`` prefix marks a framework key. The extensions map already
            # survives a round trip.
            metadata = metadata.model_copy(
                update={
                    "extensions": {
                        **metadata.extensions,
                        "_dropped_fields": dropped,
                    }
                }
            )
        return data, metadata

    def _deserialization_error(self, exception: Exception) -> DeserializationError:
        """Return a ``DeserializationError`` for *exception*, with message context."""
        assert self.metadata is not None
        context = self._build_error_context(exception)

        if self.metadata.headers and self.metadata.headers.id:
            message_id = self.metadata.headers.id
        else:
            message_id = context.get("type", "unknown")

        message_id = str(message_id) if message_id else "unknown"

        return DeserializationError(
            message_id=message_id, error=str(exception), context=context
        )

    @classmethod
    def _validate_aggregate_association(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> None:
        if not message_object.meta_.part_of:
            raise ConfigurationError(
                f"`{message_object.__class__.__name__}` is not associated with an aggregate."
            )

    @classmethod
    def _determine_expected_version(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> int | None:
        if (
            message_object._metadata.domain
            and message_object._metadata.domain.kind == MessageType.EVENT.value
            and not message_object.__class__.meta_.is_fact_event
        ):
            return cast("int | None", message_object._expected_version)  # type: ignore[union-attr]
        return None

    @classmethod
    def _ensure_headers(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> Metadata:
        if not message_object._metadata.headers:
            headers = MessageHeaders(
                type=message_object.__class__.__type__,
                time=None,
            )
            return cast(Metadata, message_object._metadata.replace(headers=headers))
        return cast(Metadata, message_object._metadata)

    @classmethod
    def _build_final_metadata(
        cls,
        metadata: Metadata,
        envelope: MessageEnvelope,
        expected_version: int | None,
    ) -> Metadata:
        domain_meta = metadata.domain
        if expected_version is not None and domain_meta is not None:
            domain_meta = domain_meta.replace(expected_version=expected_version)

        # A message rebuilt from the store carries the positions of its
        # earlier write. The store assigns new ones on this write.
        return metadata.replace(envelope=envelope, event_store=None, domain=domain_meta)

    @classmethod
    def from_domain_object(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> "Message":
        """Build a message from an event or a command.

        Raises:
            ConfigurationError: When the message class belongs to no aggregate.
        """
        cls._validate_aggregate_association(message_object)

        expected_version = cls._determine_expected_version(message_object)
        metadata = cls._ensure_headers(message_object)
        envelope = MessageEnvelope.build(message_object.payload)

        metadata_with_envelope = cls._build_final_metadata(
            metadata, envelope, expected_version
        )

        return cls(
            data=message_object.payload,
            metadata=metadata_with_envelope,
        )

    def _derive_source(self) -> str:
        from protean.domain.context import has_domain_context  # noqa: PLC0415

        if has_domain_context():
            source_uri = current_domain.config.get("source_uri")
            if source_uri:
                return cast(str, source_uri)
            return f"urn:protean:{current_domain.normalized_name}"

        if (
            self.metadata
            and self.metadata.domain
            and self.metadata.domain.stream_category
        ):
            parts = self.metadata.domain.stream_category.split("::")
            if parts[0]:
                return f"urn:protean:{parts[0]}"

        return "urn:protean:unknown"

    def _extract_subject(self) -> str | None:
        """Return the aggregate id from the stream name.

        Stream name formats:
        - Event:      ``<category>-<id>``
        - Fact event:  ``<category>-fact-<id>``
        - Command:     ``<category>:command-<id>``

        Returns ``None`` when the message has no stream. Without a stream category,
        or when the category is not a prefix of the stream, the method parses the id
        from the stream name alone. That parse can also give ``None``.
        """
        if not self.metadata or not self.metadata.headers:
            return None

        stream = self.metadata.headers.stream
        if not stream:
            return None

        category = (
            self.metadata.domain.stream_category if self.metadata.domain else None
        )

        if category:
            subject = self._subject_after_category(stream, category)
            if subject is not None:
                return subject

        return self._subject_without_category(stream)

    @staticmethod
    def _subject_after_category(stream: str, category: str) -> str | None:
        """Return the part of *stream* after a prefix of *category*, or None.

        None means that *stream* starts with none of the category prefixes.
        """
        prefixes = (
            f"{category}-fact-",  # Fact event: <category>-fact-<id>
            f"{category}:command-",  # Command: <category>:command-<id>
            f"{category}-",  # Regular event: <category>-<id>
        )
        for prefix in prefixes:
            if stream.startswith(prefix):
                return stream[len(prefix) :]
        return None

    @staticmethod
    def _subject_without_category(stream: str) -> str | None:
        """Return the id part of *stream*, parsed without its category.

        Returns None if *stream* has neither ":command-" nor "-". It also returns None
        for a plain "<category>-" with nothing after the "-". A stream that ends in
        ":command-" or "-fact-" gives an empty string.
        """
        # Command format: <anything>:command-<id>
        cmd_marker = ":command-"
        if cmd_marker in stream:
            return stream.split(cmd_marker, 1)[1]

        # Event format: last segment after final "-"
        if "-" in stream:
            # Handle <category>-fact-<id>
            if "-fact-" in stream:
                return stream.split("-fact-", 1)[1]
            # Handle <category>-<id>  (take everything after first "-")
            _, _, subject = stream.partition("-")
            return subject if subject else None

        return None

    def to_cloudevent(self) -> dict[str, Any]:
        """Serialize this message as a CloudEvents v1.0 JSON object.

        **Required attributes** (always present):

        ============= ============================================
        CE Attribute  Derived from
        ============= ============================================
        specversion   Literal ``"1.0"``
        id            ``metadata.headers.id``
        type          ``metadata.headers.type``
        source        ``source_uri`` config, or ``urn:protean:<domain>``
        ============= ============================================

        **Optional attributes** (included when available):

        ================= ============================================
        CE Attribute      Derived from
        ================= ============================================
        time              ``metadata.headers.time`` (RFC 3339)
        subject           Aggregate ID parsed from stream name
        datacontenttype   Literal ``"application/json"``
        ================= ============================================

        **Protean extensions** (``protean``-namespaced):

        ======================= ============================================
        CE Extension            Derived from
        ======================= ============================================
        traceparent             ``metadata.headers.traceparent`` (W3C)
        sequence                ``metadata.domain.sequence_id``
        proteansequencetype     ``"Integer"`` or ``"DotNotation"``
        proteancorrelationid    ``metadata.domain.correlation_id``
        proteancausationid      ``metadata.domain.causation_id``
        proteanchecksum         ``metadata.envelope.checksum``
        proteankind             ``metadata.domain.kind``
        ======================= ============================================

        User-supplied extensions from ``metadata.extensions`` (populated
        via event/command enrichers) are merged into the top level. Keys
        that start with ``_`` are left out.

        Returns:
            A dict conforming to the CloudEvents v1.0 JSON format.
            Keys with ``None`` values are omitted.

        Example::

            message = Message.from_domain_object(event)
            ce = message.to_cloudevent()
            # {
            #     "specversion": "1.0",
            #     "id": "myapp::order-abc123-1",
            #     "type": "MyApp.OrderPlaced.v1",
            #     "source": "https://orders.example.com",
            #     "time": "2026-03-02T10:30:00+00:00",
            #     "subject": "abc123",
            #     "datacontenttype": "application/json",
            #     "proteankind": "EVENT",
            #     "data": {"order_id": "abc123", ...},
            # }

        .. seealso::
            `CloudEvents v1.0.2 Specification
            <https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md>`_
        """
        assert self.metadata is not None, "Message must have metadata"

        headers = self.metadata.headers

        ce: dict[str, Any] = {
            "specversion": "1.0",
            "id": headers.id if headers else None,
            "type": headers.type if headers else None,
            "source": self._derive_source(),
        }

        if headers and headers.time:
            ce["time"] = headers.time.isoformat()
        subject = self._extract_subject()
        if subject:
            ce["subject"] = subject
        ce["datacontenttype"] = "application/json"

        ce["data"] = self.data

        ce.update(self._cloudevent_extensions(self.metadata))

        return {k: v for k, v in ce.items() if v is not None}

    @staticmethod
    def _cloudevent_extensions(metadata: "Metadata") -> dict[str, Any]:
        """Return the CloudEvents extension attributes for *metadata*.

        They are the trace context, the ``protean``-namespaced attributes, and the
        user extensions whose names do not start with ``_``.
        """
        headers = metadata.headers
        envelope = metadata.envelope
        extensions: dict[str, Any] = {}

        if headers and headers.traceparent:
            extensions["traceparent"] = headers.traceparent.to_w3c()

        if metadata.domain:
            extensions.update(Message._protean_domain_extensions(metadata.domain))

        if envelope and envelope.checksum:
            extensions["proteanchecksum"] = envelope.checksum

        # Protean reserves the ``_`` prefix for framework records that only reading
        # uses, such as ``_dropped_fields`` from lenient deserialization. Protean
        # never publishes them.
        extensions.update(
            {
                key: value
                for key, value in (metadata.extensions or {}).items()
                if not key.startswith("_")
            }
        )
        return extensions

    @staticmethod
    def _protean_domain_extensions(domain: "DomainMeta") -> dict[str, Any]:
        """Return the ``protean``-namespaced CloudEvents extensions *domain* sets."""
        extensions: dict[str, Any] = {}
        if domain.sequence_id is not None:
            extensions["sequence"] = domain.sequence_id
            extensions["proteansequencetype"] = (
                "DotNotation" if "." in domain.sequence_id else "Integer"
            )
        if domain.correlation_id is not None:
            extensions["proteancorrelationid"] = domain.correlation_id
        if domain.causation_id is not None:
            extensions["proteancausationid"] = domain.causation_id
        if domain.kind is not None:
            extensions["proteankind"] = domain.kind
        return extensions

    @classmethod
    def from_cloudevent(cls, cloudevent: dict[str, Any]) -> "Message":
        """Build a ``Message`` from a CloudEvents v1.0 JSON object.

        The method accepts any valid CloudEvents v1.0 structured-mode JSON object and
        maps its attributes into Protean's metadata.

        **Required CE attributes** → Protean mapping:

        ============= ============================================
        CE Attribute  Protean Destination
        ============= ============================================
        specversion   ``envelope.specversion`` (must be ``"1.0"``)
        id            ``headers.id``
        type          ``headers.type``
        source        ``extensions["ce_source"]``
        ============= ============================================

        **Optional CE attributes** → Protean mapping:

        ================= ============================================
        CE Attribute      Protean Destination
        ================= ============================================
        time              ``headers.time``
        subject           ``extensions["ce_subject"]``
        datacontenttype   ``extensions["ce_datacontenttype"]`` (if not JSON)
        dataschema        ``extensions["ce_dataschema"]``
        ================= ============================================

        **Protean extensions** (round-trip preservation):

        ======================= ============================================
        CE Extension            Protean Destination
        ======================= ============================================
        traceparent             ``headers.traceparent``
        proteancorrelationid    ``domain.correlation_id``
        proteancausationid      ``domain.causation_id``
        proteanchecksum         ``envelope.checksum``
        proteankind             ``domain.kind``
        sequence                ``domain.sequence_id``
        ======================= ============================================

        All other CloudEvents extension attributes are preserved in
        ``metadata.extensions``.

        Args:
            cloudevent: A dict conforming to the CloudEvents v1.0 JSON
                format (structured content mode).

        Returns:
            A ``Message`` ready for dispatch, persistence, or conversion
            to a domain object via ``to_domain_object()``.

        Raises:
            ValueError: If required CloudEvents attributes are missing
                or ``specversion`` is not ``"1.0"``.
            ValidationError: An extension attribute holds a value JSON
                cannot hold, such as a ``datetime``, ``bytes`` or ``NaN``.

        Example, consuming an external CloudEvent in a subscriber::

            @domain.subscriber(stream="orders")
            class OrderEventsSubscriber:
                def __call__(self, payload: dict) -> None:
                    message = Message.from_cloudevent(payload)
                    # Access data
                    order_id = message.data["order_id"]

        Example, round-tripping a Protean CloudEvent::

            original = Message.from_domain_object(event)
            ce = original.to_cloudevent()
            restored = Message.from_cloudevent(ce)
            domain_event = restored.to_domain_object()

        .. seealso::
            `CloudEvents v1.0.2 Specification
            <https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md>`_
        """
        cls._check_cloudevent_required(cloudevent)

        ce_data: dict[str, Any] = cloudevent.get("data", {})

        traceparent_raw = cloudevent.get("traceparent")
        checksum = cloudevent.get("proteanchecksum")

        ce_time = cls._parse_cloudevent_time(cloudevent.get("time"))

        traceparent: TraceParent | None = None
        if traceparent_raw and isinstance(traceparent_raw, str):
            traceparent = TraceParent.build(traceparent_raw)

        headers = MessageHeaders(
            id=cloudevent["id"],
            type=cloudevent["type"],
            time=ce_time,
            traceparent=traceparent,
        )

        envelope = MessageEnvelope(
            specversion=cloudevent["specversion"],
            checksum=checksum or MessageEnvelope.compute_checksum(ce_data),
        )

        domain_meta = DomainMeta(
            kind=cloudevent.get("proteankind", MessageType.EVENT.value),
            correlation_id=cloudevent.get("proteancorrelationid"),
            causation_id=cloudevent.get("proteancausationid"),
            sequence_id=cloudevent.get("sequence"),
        )

        metadata = Metadata(
            headers=headers,
            envelope=envelope,
            domain=domain_meta,
            extensions=cls._extensions_from_cloudevent(cloudevent),
        )

        return cls(data=ce_data, metadata=metadata)

    @staticmethod
    def _check_cloudevent_required(cloudevent: dict[str, Any]) -> None:
        missing = [
            attr
            for attr in ("specversion", "id", "type", "source")
            if attr not in cloudevent
        ]
        if missing:
            raise ValueError(
                f"CloudEvent is missing required attribute(s): {', '.join(missing)}"
            )

        specversion = cloudevent["specversion"]
        if specversion != "1.0":
            raise ValueError(
                f"Unsupported CloudEvents specversion '{specversion}'; "
                f"only '1.0' is supported"
            )

    @staticmethod
    def _parse_cloudevent_time(ce_time_raw: Any) -> datetime | None:
        if ce_time_raw:
            if isinstance(ce_time_raw, datetime):
                return ce_time_raw
            if isinstance(ce_time_raw, str):
                return datetime.fromisoformat(ce_time_raw)
        return None

    @staticmethod
    def _extensions_from_cloudevent(cloudevent: dict[str, Any]) -> dict[str, Any]:
        """Return the ``metadata.extensions`` for *cloudevent*.

        They hold the CloudEvents attributes with no internal field and every
        unknown extension.
        """
        _known_attrs = {
            "specversion",
            "id",
            "type",
            "source",
            "time",
            "subject",
            "datacontenttype",
            "dataschema",
            "data",
            "traceparent",
            "proteancorrelationid",
            "proteancausationid",
            "proteanchecksum",
            "proteankind",
            "sequence",
            "proteansequencetype",
        }
        ce_subject = cloudevent.get("subject")
        ce_datacontenttype = cloudevent.get("datacontenttype")
        ce_dataschema = cloudevent.get("dataschema")

        extensions: dict[str, Any] = {}

        extensions["ce_source"] = cloudevent["source"]
        if ce_subject is not None:
            extensions["ce_subject"] = ce_subject
        if ce_datacontenttype and ce_datacontenttype != "application/json":
            extensions["ce_datacontenttype"] = ce_datacontenttype
        if ce_dataschema:
            extensions["ce_dataschema"] = ce_dataschema

        extensions.update(
            {key: value for key, value in cloudevent.items() if key not in _known_attrs}
        )
        return extensions

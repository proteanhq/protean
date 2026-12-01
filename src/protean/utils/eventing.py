import contextlib
import hashlib
import inspect
import json
import logging
from collections import defaultdict
from collections.abc import Callable, Container, Mapping
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn, Self, Union, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, PrivateAttr
from pydantic import Field as PydanticField
from typing_extensions import override

from protean.core.value_object import BaseValueObject
from protean.exceptions import (
    ConfigurationError,
    DeserializationError,
    IncorrectUsageError,
    InvalidDataError,
    NotSupportedError,
)
from protean.fields.association import Association, Reference
from protean.fields.base import FieldBase
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.resolved import ResolvedField
from protean.fields.spec import FieldSpec, resolve_fieldspecs
from protean.utils import OptionalStdlibDatetime
from protean.utils.container import Element, OptionsMixin
from protean.utils.globals import _domain_now, current_domain
from protean.utils.reflection import _FIELDS, _ID_FIELD_NAME, fields

if TYPE_CHECKING:
    from protean.core.command import BaseCommand
    from protean.core.event import BaseEvent

logger = logging.getLogger(__name__)


def ensure_utc(value: datetime) -> datetime:
    """Normalize a datetime to UTC.

    Naive datetimes are assumed to already be UTC; tz-aware datetimes are
    converted to UTC, preserving the instant. This keeps stored and logged
    deadlines on a single, unambiguous timezone.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class MessageType(Enum):
    EVENT = "EVENT"
    COMMAND = "COMMAND"
    READ_POSITION = "READ_POSITION"


class MessageEnvelope(BaseValueObject):
    """Message envelope containing integrity and versioning information."""

    specversion: str = "1.0"
    checksum: str | None = None

    @classmethod
    def build(cls, payload: dict[str, Any]) -> "MessageEnvelope":
        return cls(checksum=cls.compute_checksum(payload))

    @classmethod
    def compute_checksum(cls, payload: dict[str, Any]) -> str:
        """Compute checksum for message integrity validation."""
        json_data = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(json_data.encode("utf-8")).hexdigest()


class TraceParent(BaseValueObject):
    """Represents the trace context for distributed tracing (OpenTelemetry compatible)

    Format:
    traceparent: 00-<trace_id>-<parent_id>-<trace_flags>
    """

    trace_id: str
    parent_id: str
    sampled: bool = False

    @classmethod
    def build(cls, traceparent: str) -> "TraceParent | None":
        if not isinstance(traceparent, str):
            logger.error(f"Traceparent is not a string: {traceparent!r}")
            return None
        try:
            parts = traceparent.split("-")
            if len(parts) != 4:
                raise ValueError("Traceparent must have 4 parts separated by hyphens")

            version, trace_id, parent_id, trace_flags = parts

            # Version should always be "00" for current W3C spec
            if version != "00":
                raise ValueError(f"Unsupported traceparent version: {version}")

            # ``trace_flags`` is an 8-bit field; only the low bit (0x01) is the
            # W3C "sampled" flag. Higher bits (e.g. 0x02 RANDOM_TRACE_ID, set by
            # OpenTelemetry >= 1.43) must be masked off rather than compared as a
            # literal string, otherwise a header like "03" (SAMPLED|RANDOM) would
            # be misread as unsampled.
            sampled = bool(int(trace_flags, 16) & 0x01)
            return cls(trace_id=trace_id, parent_id=parent_id, sampled=sampled)
        except ValueError as e:
            logger.error(f"Error parsing traceparent: {e}")
            logger.error(f"Provided traceparent: {traceparent}")
            return None

    def to_w3c(self) -> str:
        """Return the W3C traceparent header string format."""
        return f"00-{self.trace_id}-{self.parent_id}-{'01' if self.sampled else '00'}"

    @property
    def correlation_id(self) -> str:
        return self.trace_id

    @property
    def causation_id(self) -> str:
        return self.parent_id


class MessageHeaders(BaseValueObject):
    """Structured headers for message metadata"""

    # Event Format: <domain-name>.<class-name>.<version>.<aggregate-id>.<aggregate-version>
    # Command Format: <domain-name>.<class-name>.<version>
    id: str | None = None

    # Time of event generation
    time: OptionalStdlibDatetime = None

    # Type of the event
    # Format: <domain-name>.<event-class-name>.<event-version>
    type: str | None = None

    # Name of the stream to which the event/command is written
    stream: str | None = None

    # OpenTelemetry compatible, W3C-spec compliant trace context
    traceparent: TraceParent | None = None

    # Caller-provided key for command deduplication
    idempotency_key: str | None = None

    # Absolute deadline (UTC) after which a command must not be executed.
    # Propagated through the message chain so downstream commands inherit it.
    deadline: OptionalStdlibDatetime = None

    @classmethod
    def build(cls, **kwargs: Any) -> "MessageHeaders":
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
    """Generate a new correlation ID (UUID4 hex, no dashes).

    Used as fallback when no external correlation ID is provided
    at the entry point (domain.process()).
    """
    return uuid4().hex


class DomainMeta(BaseValueObject):
    # Fully Qualified Name of the event/command
    fqn: str | None = None

    # Kind of the object — "EVENT" or "COMMAND"
    kind: str | None = None

    # Name of the stream that originated this event/command
    origin_stream: str | None = None

    # Stream category
    stream_category: str | None = None

    # Version of the event (overridable via __version__ class attr)
    version: int = 1

    # Sequence of the event in the aggregate (version after persistence)
    sequence_id: str | None = None

    # Sync or Async?
    asynchronous: bool = True

    # Version that the stream is expected to be when the message is written
    expected_version: int | None = None

    # Processing priority for event routing through priority lanes.
    # Stored so the Engine can reconstruct the processing_priority() context
    # when handling commands asynchronously.
    priority: int = 0

    # Correlation ID: constant across an entire causal chain.
    # A flexible string — often provided by the external caller
    # (frontend, API gateway). Auto-generated (UUID4 hex) only
    # when no external ID is provided at the entry point.
    correlation_id: str | None = None

    # Causation ID: the message ID (headers.id) of the immediate
    # parent message that caused this one. Always a Protean
    # message ID (e.g. "testdomain::order-abc123-3"). None for
    # root messages (the first command in a chain).
    causation_id: str | None = None


class EventStoreMeta(BaseValueObject):
    # The ordinal position of the message in the entire message store (may have gaps)
    global_position: int | None = None

    # The ordinal position of the message in its stream (gapless)
    position: int | None = None


class Metadata(BaseValueObject):
    """Complete metadata for a domain message (event or command).

    Attributes:
        headers: Transport-level metadata (id, type, stream, time, traceparent).
        envelope: Integrity and versioning (specversion, checksum).
        domain: Domain-level metadata (fqn, kind, correlation/causation IDs, etc.).
        event_store: Store-level metadata (positions), set after persistence.
        extensions: User-provided metadata populated by message enrichment hooks.
            Registered via ``domain.register_event_enricher()`` or
            ``domain.register_command_enricher()``.  Persisted alongside all
            other metadata and survives serialization round-trips.
    """

    headers: MessageHeaders
    envelope: MessageEnvelope | None = PydanticField(default_factory=MessageEnvelope)
    domain: DomainMeta | None = None
    event_store: EventStoreMeta | None = None
    extensions: dict[str, Any] = PydanticField(default_factory=dict)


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
    # Also preserve envelope if it exists
    existing_envelope = (
        incoming.envelope if incoming and hasattr(incoming, "envelope") else None
    )

    # Preserve stream in headers if it exists
    existing_stream = None
    if (
        incoming
        and hasattr(incoming, "headers")
        and incoming.headers
        and hasattr(incoming.headers, "stream")
    ):
        existing_stream = incoming.headers.stream

    # Create new headers with stream if needed
    if existing_stream:
        headers = MessageHeaders(**{**headers.to_dict(), "stream": existing_stream})

    metadata_kwargs: dict[str, Any] = {"headers": headers, "domain": domain_meta}
    if existing_envelope is not None:
        metadata_kwargs["envelope"] = existing_envelope
    # Preserve extensions from incoming metadata (set by message enrichers,
    # and lenient-deserialization dropped-field records).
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
    own_annots: dict[str, Any], candidates: dict[str, Any]
) -> dict[str, None]:
    """Replace each ``ValueObject`` field in *candidates* with a direct type
    annotation in *own_annots*.

    A required field is annotated with the value object class. An optional
    field is annotated as the class or None. Returns the names of the
    optional fields, each mapped to the None default it needs.
    """
    defaults_to_set: dict[str, None] = {}
    for name, value in candidates.items():
        if not isinstance(value, ValueObjectField):
            continue
        vo_cls = value.value_object_cls
        if value.required:
            own_annots[name] = vo_cls
        else:
            own_annots[name] = cast(Any, vo_cls) | None
            defaults_to_set[name] = None
    return defaults_to_set


# ---------------------------------------------------------------------------
# BaseMessageType
# ---------------------------------------------------------------------------
class BaseMessageType(Element, BaseModel, OptionsMixin):
    """Base class for Command and Event element classes.

    Fields are declared using standard Python type annotations with optional
    ``Field`` constraints.
    """

    element_type: ClassVar[str] = ""

    if TYPE_CHECKING:
        # Assigned dynamically in ``__init_subclass__`` (never on the base
        # itself); declared here only so static checkers see the attribute.
        __version__: ClassVar[int]
        # True when the subclass declared ``__version__`` as a class attribute,
        # recorded in ``__init_subclass__`` before defaulting so
        # ``_resolve_declared_version`` can reject also passing ``version=`` to
        # the decorator.
        _version_is_explicit: ClassVar[bool]
        # Assigned at registration via ``setattr(cls, "__type__", ...)`` in
        # protean.domain.type_manager / handler_setup — a str type string.
        __type__: ClassVar[str]

    model_config = ConfigDict(
        extra="forbid",
        ignored_types=(
            FieldSpec,
            FieldBase,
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

    # ``is_fact_event`` is framework-set metadata (assigned during fact-event
    # generation), not a user-facing option. It keeps a default in
    # ``_default_options`` so ``meta_.is_fact_event`` is always present, but is
    # declared internal here so ``derive_element_class`` rejects user input.
    _internal_options: ClassVar[frozenset[str]] = frozenset({"is_fact_event"})

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("aggregate_cluster", None),
        ("part_of", None),
        ("is_fact_event", False),
        ("published", False),
        ("suppress_checks", ()),
        ("version", None),
        # The replacement for a deprecated event (an Event class or a name
        # string). `deprecated` itself is the universal element option.
        ("superseded_by", None),
        # Per-message override for lenient deserialization: True/False forces
        # the mode for this class; None (default) defers to the domain's
        # `lenient_deserialization` config key.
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
        return super().__new__(cls)

    @override
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)

        # Version resolution. The `__version__` class-attribute form is
        # resolved here (at class creation). The `version=` decorator option
        # cannot be — `__init_subclass__` runs before the decorator populates
        # `meta_` — so it is applied later by `_resolve_declared_version`, called
        # from `_derive_element_class`. Record whether `__version__` was declared
        # explicitly (before we default it) so that resolver can reject setting
        # both.
        cls._version_is_explicit = "__version__" in cls.__dict__
        if cls._version_is_explicit:
            _validate_version(cls.__version__, f"`{cls.__name__}.__version__`")
        elif not hasattr(cls, "__version__"):
            cls.__version__ = 1

        # Initialize invariant storage
        setattr(cls, "_invariants", defaultdict(dict))
        # Set empty __container_fields__ as placeholder
        setattr(cls, _FIELDS, {})

        # Convert ValueObject descriptors to direct type annotations
        # (commands/events don't need shadow fields — VOs serialize as nested dicts)
        cls._convert_vo_descriptors()

        # Resolve FieldSpec declarations before Pydantic processes annotations
        cls._resolve_fieldspecs()

        # Validate that only basic field types are used (no associations/references)
        cls.__validate_for_basic_field_types()

    @classmethod
    def _resolve_declared_version(cls) -> None:
        """Apply the ``version=`` decorator option to ``__version__``.

        Called from ``_derive_element_class`` once ``meta_`` is populated,
        because ``__init_subclass__`` runs too early to observe the decorator
        option.
        The class-attribute form (``__version__ = N``) is resolved eagerly in
        ``__init_subclass__``; this method only handles the decorator option and
        rejects declaring the version both ways.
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
        """Convert ValueObject descriptors to direct type annotations.

        Commands/Events don't need shadow fields, because VOs serialize as
        nested dicts.  This converts ``email = ValueObject(Email)`` to
        the equivalent of ``email: Email | None = None``.
        """
        own_annots = inspect.get_annotations(cls)

        # 1. Assignment style: ``email = ValueObject(Email)``
        assigned = {
            name: value
            for name, value in vars(cls).items()
            if isinstance(value, ValueObjectField)
        }
        defaults_to_set = _annotate_value_object_fields(own_annots, assigned)

        # 2. Annotation style: ``email: ValueObject(Email)``
        defaults_to_set.update(
            _annotate_value_object_fields(own_annots, dict(own_annots))
        )

        # Remove descriptors from namespace
        for name in assigned:
            with contextlib.suppress(AttributeError):
                delattr(cls, name)

        # Set defaults for optional VO fields
        for name, default in defaults_to_set.items():
            setattr(cls, name, default)

        cls.__annotations__ = own_annots

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        resolve_fieldspecs(cls)

    @classmethod
    def __validate_for_basic_field_types(cls) -> None:
        """Reject association/reference field descriptors in Commands and Events."""
        for field_name, field_obj in vars(cls).items():
            if isinstance(field_obj, (Association, Reference)):
                raise IncorrectUsageError(
                    f"Commands and Events can only contain basic field types. "
                    f"Remove {field_name} ({field_obj.__class__.__name__}) from class {cls.__name__}"
                )

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        """Called by Pydantic AFTER model_fields are fully populated."""
        super().__pydantic_init_subclass__(**kwargs)

        # Build __container_fields__ bridge from Pydantic model_fields
        fields_dict: dict[str, ResolvedField] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        setattr(cls, _FIELDS, fields_dict)

        # Track id field
        if not cls.meta_.abstract:
            cls.__track_id_field()

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        if not getattr(self, "_initialized", False):
            super().__setattr__(name, value)
        else:
            raise IncorrectUsageError(
                "Event/Command Objects are immutable and cannot be modified once created"
            )

    @classmethod
    def __track_id_field(cls) -> None:
        """Check if an identifier field has been associated with the event/command.

        When an identifier is provided, its value is used to construct
        unique stream name."""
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
        """Return the payload of the event/command."""
        return {
            fname: shim.as_dict(getattr(self, fname, None))
            for fname, shim in getattr(self, _FIELDS, {}).items()
        }

    @override
    def __eq__(self, other: object) -> bool:
        """Equivalence check based only on identifier."""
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
        return self_id == other_id

    @override
    def __hash__(self) -> int:
        """Hash based on data."""
        return hash(json.dumps(self.payload, sort_keys=True))

    def to_dict(self) -> dict[str, Any]:
        """Return data as a dictionary, including metadata."""
        result = self.payload.copy()
        if self._metadata:
            result["_metadata"] = self._metadata.to_dict()
        return result


class Message(Element, BaseModel, OptionsMixin):
    """Generic message class
    It provides concrete implementations for:
    - ID generation
    - Payload construction
    - Serialization and De-serialization
    - Message format versioning for schema evolution
    """

    model_config = ConfigDict(extra="forbid")

    # JSON representation of the message body
    data: dict[str, Any] = {}

    # JSON representation of the message metadata
    metadata: Metadata | None = None

    _default_options: ClassVar[list[tuple[str, Any]]] = []

    def to_dict(self) -> dict[str, Any]:
        """Return data as a dictionary."""
        result: dict[str, Any] = {"data": self.data}
        result["metadata"] = self.metadata.to_dict() if self.metadata else None
        return result

    def to_external_dict(self) -> dict[str, Any]:
        """Return message dict with internal metadata stripped for external dispatch.

        Keeps transport and domain-level fields needed by external consumers:
        headers (id, type, time, stream, traceparent), domain context
        (fqn, kind, version, sequence_id, correlation_id, causation_id,
        origin_stream, stream_category), and user-provided extensions.

        Strips internal-only fields: domain.expected_version,
        domain.asynchronous, domain.priority, event_store positions,
        and envelope.checksum.

        The ``metadata.headers.id`` field serves as the idempotency /
        deduplication key for external consumers.
        """
        result: dict[str, Any] = {"data": self.data}
        if self.metadata:
            meta_dict: dict[str, Any] = {}
            # Headers — keep all (id, type, time, stream, traceparent)
            if self.metadata.headers:
                meta_dict["headers"] = self.metadata.headers.to_dict()
            # Domain — strip internal fields
            if self.metadata.domain:
                domain_dict = self.metadata.domain.to_dict()
                for key in ("expected_version", "asynchronous", "priority"):
                    domain_dict.pop(key, None)
                meta_dict["domain"] = domain_dict
            # Envelope — keep specversion only
            meta_dict["envelope"] = {"specversion": "1.0"}
            # Extensions — keep all (user-provided enrichments)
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
        """Migrate legacy flat metadata format to nested structure.

        Old Protean versions stored metadata as flat keys (id, fqn, kind,
        type, stream, timestamp, sequence_id, etc.).  Current versions use
        nested sub-objects (headers, domain, envelope).  This method detects
        the old format and reshapes it in-place so that the normal
        _build_* helpers and the Metadata constructor work unchanged.
        """
        # Detect legacy format: has flat keys like 'fqn' but no 'headers'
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

        # Old payload_hash is incompatible with new SHA-256 checksum; discard it
        metadata_dict.pop("payload_hash", None)
        metadata_dict["envelope"] = {
            "specversion": "1.0",
            "checksum": None,
        }

    @classmethod
    def _normalize_version(cls, metadata_dict: dict[str, Any]) -> None:
        """Normalize legacy string versions (e.g. "v1") to integers.

        Old Protean versions stored version as a string like "v1".
        Current versions use plain integers. This converts in-place.
        """
        domain = metadata_dict.get("domain")
        if domain and isinstance(domain, dict):
            v = domain.get("version")
            if isinstance(v, str):
                domain["version"] = int(v.lstrip("vV"))

    @classmethod
    def _build_envelope(
        cls, metadata_dict: dict[str, Any], message: Mapping[str, Any]
    ) -> None:
        """Build envelope within metadata if not present."""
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
        """Build headers within metadata if not present."""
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
        """Add EventStoreMeta if position and global_position are present."""
        if "position" in message or "global_position" in message:
            metadata_dict["event_store"] = EventStoreMeta(
                position=message.get("position"),
                global_position=message.get("global_position"),
            )

    @classmethod
    def _validate_and_raise(cls, msg: "Message", message: Mapping[str, Any]) -> None:
        """Validate message integrity and raise error if validation fails."""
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
        """Extract message ID from message or return 'unknown'."""
        assert msg.metadata is not None
        if msg.metadata.headers and msg.metadata.headers.id:
            return msg.metadata.headers.id
        return str(message.get("id", "unknown"))

    @classmethod
    def _extract_message_type(cls, msg: "Message", message: Mapping[str, Any]) -> str:
        """Extract message type from message or return 'unknown'."""
        assert msg.metadata is not None
        if msg.metadata.headers and msg.metadata.headers.type:
            return msg.metadata.headers.type
        return str(message.get("type", "unknown"))

    @classmethod
    def _extract_stream_name(cls, metadata_dict: dict[str, Any]) -> str:
        """Extract stream name from metadata or return 'unknown'."""
        return str(metadata_dict.get("headers", {}).get("stream", "unknown"))

    @classmethod
    def _handle_key_error(cls, e: KeyError, message: Mapping[str, Any]) -> NoReturn:
        """Handle KeyError by converting to DeserializationError with context."""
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
        """Deserialize a message from its dictionary representation."""
        try:
            metadata_dict = message["metadata"]

            # Migrate legacy flat metadata to nested structure
            cls._migrate_legacy_metadata(metadata_dict)

            # Normalize legacy string versions (e.g. "v1" -> 1)
            cls._normalize_version(metadata_dict)

            # Build metadata components
            cls._build_envelope(metadata_dict, message)
            cls._build_headers(metadata_dict, message)
            cls._build_event_store_meta(metadata_dict, message)

            # Create the message object
            msg = Message(
                data=message["data"],
                metadata=metadata_dict,
            )

            # Validate integrity if requested
            assert msg.metadata is not None
            if validate and msg.metadata.envelope and msg.metadata.envelope.checksum:
                cls._validate_and_raise(msg, message)

            return msg

        except KeyError as e:
            cls._handle_key_error(e, message)

    def verify_integrity(self) -> bool:
        """Verify message integrity using checksum validation.

        Computes the current checksum and compares it with the stored checksum
        to verify message integrity.

        Returns:
            bool: True if message integrity is valid, False otherwise
        """
        if (
            not self.metadata
            or not self.metadata.envelope
            or not self.metadata.envelope.checksum
        ):
            return False  # No checksum available for validation

        current_checksum = MessageEnvelope.compute_checksum(self.data)
        return current_checksum == self.metadata.envelope.checksum

    def _validate_message_kind(self) -> None:
        """Validate that the message kind is supported for deserialization."""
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
        """Get the element class for the message type."""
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
        """Build detailed error context for debugging."""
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
        """Safely get nested attribute from object."""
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
        """Rename old payload keys onto their current fields via ``renamed_from``.

        For each field declaring ``renamed_from``, if the payload carries an
        old alias key, resolve it onto the current field name: the first stored
        alias is moved onto the current name (when that name is absent), and any
        remaining/stale alias keys are dropped so ``extra="forbid"`` does not
        reject them. The current name always wins if both are present. A copy is
        made only when an alias actually needs handling (the common no-rename
        path returns the original dict untouched).

        An alias that is itself a live field name is ignored (a field cannot be
        renamed from one that still exists), so a live field's value is never
        clobbered; presence is evaluated against the working copy so two fields
        sharing an alias cannot double-claim the same key.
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
        """Return the ``renamed_from`` aliases of *field_obj* that are keys of
        *payload* and are not themselves live field names."""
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
        """Move the first alias in *present* onto *field_name* in *resolved*
        unless the field is already there, and drop the other alias keys."""
        if field_name not in resolved:
            # Adopt the first stored alias as the field's value.
            resolved[field_name] = resolved.pop(present[0])
            present = present[1:]
        # Drop stale alias keys (current name already won, or a duplicate).
        for alias in present:
            resolved.pop(alias, None)

    @staticmethod
    def _is_lenient(element_cls: type) -> bool:
        """Whether unknown fields should be dropped when deserializing this class.

        The per-class ``lenient`` meta option wins when set (``True``/``False``);
        otherwise the domain's ``lenient_deserialization`` config key applies
        (default ``False``, meaning strict).
        """
        per_class = getattr(getattr(element_cls, "meta_", None), "lenient", None)
        if per_class is not None:
            return bool(per_class)
        return bool(current_domain.config.get("lenient_deserialization", False))

    @staticmethod
    def _drop_unknown_fields(
        element_cls: type, data: dict[str, Any]
    ) -> tuple[dict[str, Any], list[str]]:
        """Split *data* into (known fields, sorted dropped unknown field names).

        A key is unknown when it names no field on the current class. The
        original dict is returned untouched when there is nothing to drop.
        """
        known = fields(element_cls).keys()
        dropped = sorted(key for key in data if key not in known)
        if not dropped:
            return data, dropped
        kept = {key: value for key, value in data.items() if key in known}
        return kept, dropped

    def to_domain_object(self) -> Union["BaseEvent", "BaseCommand"]:
        """Convert this message back to its original domain object.

        If the stored type string doesn't match any registered event/command
        (e.g. an old version), the domain's upcaster chain is consulted to
        transform the payload to the current schema before construction.
        """
        assert self.metadata is not None
        try:
            self._validate_message_kind()

            element_cls, data = self._resolve_element_class(self.metadata.headers.type)

            # Map old field names in the stored payload onto renamed fields, so
            # a payload written before a rename loads without an upcaster.
            data = self._resolve_field_aliases(element_cls, data)

            data, metadata = self._drop_fields_when_lenient(element_cls, data)

            element_factory = cast(
                "Callable[..., BaseEvent | BaseCommand]", element_cls
            )
            return element_factory(_metadata=metadata, _rebuild=True, **data)

        # any failure is re-raised as DeserializationError with context
        except Exception as e:
            raise self._deserialization_error(e) from e

    def _resolve_element_class(
        self, type_string: str | None
    ) -> tuple[type, dict[str, Any]]:
        """Return the registered class for *type_string* and the payload to
        build it from.

        If the type string is not registered (e.g. an old version), the
        domain's upcaster chain resolves the class and upcasts the payload.
        """
        element_cls = (
            current_domain._events_and_commands.get(type_string)
            if type_string is not None
            else None
        )
        if element_cls is not None:
            return element_cls, self.data

        # Direct lookup failed — try upcasting from an older version.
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

        # Parse "DomainName.EventName.v1" → base + int version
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
        # Lenient mode: drop fields no longer on the class (recording them on
        # the metadata) rather than letting ``extra="forbid"`` reject them.
        # Runs after alias resolution so a renamed old key is kept, not
        # dropped as unknown.
        metadata = self.metadata
        if not self._is_lenient(element_cls):
            return data, metadata
        data, dropped = self._drop_unknown_fields(element_cls, data)
        if dropped:
            # Record dropped fields under a framework-namespaced key in
            # the (already round-trip-preserved) extensions map.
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
        """Build the ``DeserializationError`` that reports *exception* with the
        message's id and context."""
        assert self.metadata is not None
        context = self._build_error_context(exception)

        if self.metadata.headers and self.metadata.headers.id:
            message_id = self.metadata.headers.id
        else:
            message_id = context.get("type", "unknown")

        # Ensure message_id is never None
        message_id = str(message_id) if message_id else "unknown"

        return DeserializationError(
            message_id=message_id, error=str(exception), context=context
        )

    @classmethod
    def _validate_aggregate_association(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> None:
        """Validate that the message object is associated with an aggregate."""
        if not message_object.meta_.part_of:
            raise ConfigurationError(
                f"`{message_object.__class__.__name__}` is not associated with an aggregate."
            )

    @classmethod
    def _determine_expected_version(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> int | None:
        """Determine the expected version for the message.

        Returns expected version for non-fact events, None otherwise.
        """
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
        """Ensure metadata has headers set correctly."""
        if not message_object._metadata.headers:
            headers = MessageHeaders(
                type=message_object.__class__.__type__,
                time=None,  # Don't set time for converted messages
            )
            metadata_dict = message_object._metadata.to_dict()
            metadata_dict["headers"] = headers
            return Metadata(**metadata_dict)
        return cast(Metadata, message_object._metadata)

    @classmethod
    def _build_final_metadata(
        cls,
        metadata: Metadata,
        envelope: MessageEnvelope,
        expected_version: int | None,
    ) -> Metadata:
        """Build final metadata with envelope and expected version."""
        metadata_dict = metadata.to_dict()
        metadata_dict["envelope"] = envelope
        # A message rebuilt from the store carries the positions of its
        # earlier write. The store assigns new ones on this write.
        metadata_dict["event_store"] = None

        if expected_version is not None and metadata_dict.get("domain"):
            metadata_dict["domain"]["expected_version"] = expected_version

        return Metadata(**metadata_dict)

    @classmethod
    def from_domain_object(
        cls, message_object: Union["BaseEvent", "BaseCommand"]
    ) -> "Message":
        """Create a message from a domain event or command."""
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

    # ── CloudEvents v1.0 serialization ───────────────────────────────

    def _derive_source(self) -> str:
        """Derive the CloudEvents ``source`` URI-reference.

        With an active domain context:
        1. ``current_domain.config["source_uri"]`` if configured.
        2. Otherwise ``urn:protean:<normalized domain name>``.

        Without a domain context:
        1. Domain name extracted from ``metadata.domain.stream_category``
           (format ``<domain>::<aggregate>``) → ``urn:protean:<domain>``.
        2. ``"urn:protean:unknown"`` as a last resort.
        """
        from protean.domain.context import has_domain_context  # noqa: PLC0415

        # 1. Configured source_uri, when a domain context is active
        if has_domain_context():
            source_uri = current_domain.config.get("source_uri")
            if source_uri:
                return cast(str, source_uri)
            # Fall back to domain name
            return f"urn:protean:{current_domain.normalized_name}"

        # 2. Extract from stream_category
        if (
            self.metadata
            and self.metadata.domain
            and self.metadata.domain.stream_category
        ):
            parts = self.metadata.domain.stream_category.split("::")
            if parts[0]:
                return f"urn:protean:{parts[0]}"

        # 3. Last resort
        return "urn:protean:unknown"

    def _extract_subject(self) -> str | None:
        """Extract the aggregate identifier from the stream name.

        Stream name formats:
        - Event:      ``<category>-<id>``
        - Fact event:  ``<category>-fact-<id>``
        - Command:     ``<category>:command-<id>``

        Returns ``None`` when the message has no stream. When the stream
        category is missing or is not a prefix of the stream, the id is parsed
        from the stream name alone, which can also give ``None``.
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
        """Return the part of *stream* after its *category* prefix, or None if
        *stream* does not start with one of the category's prefixes."""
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
        """Return the identifier part of *stream*, parsed without knowing its
        category.

        Returns None if *stream* has neither ":command-" nor "-", or if it
        is a plain "<category>-" with nothing after the "-". A stream that
        ends in ":command-" or "-fact-" gives an empty string."""
        # Command format: <anything>:command-<id>
        cmd_marker = ":command-"
        if cmd_marker in stream:
            return stream.split(cmd_marker, 1)[1]

        # Event format: last segment after final "-"
        # Only attempt if stream contains "-"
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

        # Required attributes
        ce: dict[str, Any] = {
            "specversion": "1.0",
            "id": headers.id if headers else None,
            "type": headers.type if headers else None,
            "source": self._derive_source(),
        }

        # Optional context attributes
        if headers and headers.time:
            ce["time"] = headers.time.isoformat()
        subject = self._extract_subject()
        if subject:
            ce["subject"] = subject
        ce["datacontenttype"] = "application/json"

        # Data
        ce["data"] = self.data

        ce.update(self._cloudevent_extensions(self.metadata))

        # Strip None values
        return {k: v for k, v in ce.items() if v is not None}

    @staticmethod
    def _cloudevent_extensions(metadata: "Metadata") -> dict[str, Any]:
        """Return the CloudEvents extension attributes for *metadata*: the
        trace context, the ``protean``-namespaced attributes, and the user
        extensions whose names do not start with ``_``."""
        headers = metadata.headers
        envelope = metadata.envelope
        extensions: dict[str, Any] = {}

        # W3C Trace Context
        if headers and headers.traceparent:
            extensions["traceparent"] = headers.traceparent.to_w3c()

        # Protean-namespaced extensions
        if metadata.domain:
            extensions.update(Message._protean_domain_extensions(metadata.domain))

        if envelope and envelope.checksum:
            extensions["proteanchecksum"] = envelope.checksum

        # User extensions from enrichers. Protean reserves the `_` prefix for
        # framework-internal, read-time-only records (e.g. `_dropped_fields`
        # from lenient deserialization); these are never published to the wire,
        # so they are excluded from the emitted CloudEvent.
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
        """Return the ``protean``-namespaced CloudEvents extensions that
        *domain* has values for."""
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
        """Construct a Protean ``Message`` from a CloudEvents v1.0 JSON object.

        Protean is a compliant CloudEvents consumer: this method accepts
        any valid CloudEvents v1.0 structured-mode JSON object and maps
        its attributes into Protean's internal metadata structure.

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

        # ── Extract known attributes ──
        ce_data: dict[str, Any] = cloudevent.get("data", {})

        # Protean extensions
        traceparent_raw = cloudevent.get("traceparent")
        checksum = cloudevent.get("proteanchecksum")

        ce_time = cls._parse_cloudevent_time(cloudevent.get("time"))

        # ── Parse traceparent ──
        traceparent: TraceParent | None = None
        if traceparent_raw and isinstance(traceparent_raw, str):
            traceparent = TraceParent.build(traceparent_raw)

        # ── Build headers ──
        headers = MessageHeaders(
            id=cloudevent["id"],
            type=cloudevent["type"],
            time=ce_time,
            traceparent=traceparent,
        )

        # ── Build envelope ──
        envelope = MessageEnvelope(
            specversion=cloudevent["specversion"],
            checksum=checksum or MessageEnvelope.compute_checksum(ce_data),
        )

        # ── Build domain meta ──
        domain_meta = DomainMeta(
            kind=cloudevent.get("proteankind", MessageType.EVENT.value),
            correlation_id=cloudevent.get("proteancorrelationid"),
            causation_id=cloudevent.get("proteancausationid"),
            sequence_id=cloudevent.get("sequence"),
        )

        # ── Assemble metadata ──
        metadata = Metadata(
            headers=headers,
            envelope=envelope,
            domain=domain_meta,
            extensions=cls._extensions_from_cloudevent(cloudevent),
        )

        return cls(data=ce_data, metadata=metadata)

    @staticmethod
    def _check_cloudevent_required(cloudevent: dict[str, Any]) -> None:
        """Raise ``ValueError`` if *cloudevent* lacks a required attribute or
        its ``specversion`` is not ``"1.0"``."""
        # ── Validate required attributes ──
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
        """Return the CloudEvent ``time`` as a datetime, parsing an ISO 8601
        string, or None if it is absent or of another type."""
        if ce_time_raw:
            if isinstance(ce_time_raw, datetime):
                return ce_time_raw
            if isinstance(ce_time_raw, str):
                return datetime.fromisoformat(ce_time_raw)
        return None

    @staticmethod
    def _extensions_from_cloudevent(cloudevent: dict[str, Any]) -> dict[str, Any]:
        """Return the ``metadata.extensions`` for *cloudevent*: the CloudEvents
        attributes with no internal field, and every unknown extension."""
        # Known CE/Protean attribute names to exclude from extensions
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

        # Preserve CE-specific attributes that have no internal field
        extensions["ce_source"] = cloudevent["source"]
        if ce_subject is not None:
            extensions["ce_subject"] = ce_subject
        if ce_datacontenttype and ce_datacontenttype != "application/json":
            extensions["ce_datacontenttype"] = ce_datacontenttype
        if ce_dataschema:
            extensions["ce_dataschema"] = ce_dataschema

        # Collect unknown CE extensions
        extensions.update(
            {key: value for key, value in cloudevent.items() if key not in _known_attrs}
        )
        return extensions

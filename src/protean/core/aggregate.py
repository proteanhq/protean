"""Aggregate module providing the base class for aggregate root entities."""

import functools
import inspect
import logging
import typing
from collections import defaultdict
from collections.abc import Mapping
from enum import Enum
from functools import partial
from types import TracebackType
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

from pydantic import Field as PydanticField
from pydantic import PrivateAttr
from typing_extensions import override

from protean._deprecation import (
    external_stacklevel,
    warn_deprecated,
    warn_from_registry,
)
from protean.core.entity import (
    BaseEntity,
    _EntitySnapshot,
    _EntityState,
    _restore_entities,
    _snapshot_entity,
    _snapshot_entity_trees,
)
from protean.core.event import BaseEvent
from protean.core.value_object import _project_resolved_field, value_object_from_entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, HasOne, Reference, ValueObject
from protean.fields.basic import ValueObjectList
from protean.fields.resolved import ResolvedField
from protean.fields.tempdata import AssociationCache
from protean.utils import (
    DomainObjects,
    Processing,
    _derive_element_class,
    _generate_identity,
    fqn,
    inflection,
)
from protean.utils.container import DerivedDefault
from protean.utils.eventing import DomainMeta, MessageEnvelope, MessageHeaders, Metadata
from protean.utils.globals import current_domain
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    association_fields,
    declared_fields,
    fields,
    reference_fields,
    value_object_fields,
)
from protean.utils.telemetry import inject_traceparent_from_context

logger = logging.getLogger(__name__)


def _dropped_helper(*args: Any, **kwargs: Any) -> None:
    """Stand-in for the ``add_``/``remove_`` helper of a reserved association
    during replay. It accepts any arguments and does nothing."""
    return


def _next_event_identity(
    aggregate: "BaseAggregate", event: Any, stream: str
) -> tuple[str, str]:
    """Return the ``(message id, sequence id)`` pair for an event the aggregate
    raises.

    On an event-sourced aggregate, a non-fact event first moves ``_version``
    up by one, and both ids come from the new version. Otherwise both ids
    combine the aggregate version with the event's position in ``_events``.
    """
    if aggregate.meta_.is_event_sourced:
        if not event.__class__.meta_.is_fact_event:
            aggregate._version += 1

        return f"{stream}-{aggregate._version}", f"{aggregate._version}"

    aggregate_version = max(aggregate._version, aggregate._next_version)
    event_number = len(aggregate._events) + 1
    return (
        f"{stream}-{aggregate_version}.{event_number}",
        f"{aggregate_version}.{event_number}",
    )


def _recorded_event_headers(
    event: Any, stream: str, event_identity: str
) -> MessageHeaders:
    """Build the headers for an event the aggregate raises.

    The event's own ``time`` and ``traceparent`` headers carry over when set.
    """
    # Carry forward an existing traceparent from the event's original
    # metadata, or inject the current OTEL span context so that events
    # raised during handler execution remain part of the distributed trace.
    traceparent = (
        event._metadata.headers.traceparent
        if event._metadata.headers and event._metadata.headers.traceparent
        else None
    )
    if traceparent is None:
        traceparent = inject_traceparent_from_context()

    return MessageHeaders(
        id=event_identity,
        type=event.__class__.__type__,
        stream=stream,
        time=event._metadata.headers.time
        if (event._metadata.headers and event._metadata.headers.time)
        else None,
        traceparent=traceparent,
    )


def _run_event_enrichers(
    event: Any, aggregate: "BaseAggregate", metadata: Metadata
) -> Metadata:
    """Return ``metadata`` with the domain's event enrichers' extensions added.

    Returns ``metadata`` itself when no enricher adds an extension and the
    metadata had none.
    """
    if not current_domain._event_enrichers:
        return metadata

    extensions = dict(metadata.extensions)
    for enricher in current_domain._event_enrichers:
        result = enricher(event, aggregate)
        if result:
            extensions.update(result)
    if not extensions:
        return metadata
    return Metadata(
        headers=metadata.headers,
        envelope=metadata.envelope,
        domain=metadata.domain,
        event_store=metadata.event_store,
        extensions=extensions,
    )


class BaseAggregate(BaseEntity):
    """Base class for aggregate roots. An aggregate owns a cluster of domain
    objects, enforces their consistency rules and marks a transaction boundary.

    An aggregate has everything an entity has (fields, identity, invariants).
    It adds a version for optimistic concurrency, ``raise_()`` for domain
    events, and ``from_events()`` to rebuild an event-sourced aggregate. The
    Aggregates guide covers usage.

    **Meta Options**

    | Option | Type | Description |
    |--------|------|-------------|
    | ``event_sourced`` | ``bool`` | Enable event-sourcing mode (default: ``False``). |
    | ``fact_events`` | ``bool`` | Auto-generate fact events on persistence (default: ``False``). |
    | ``stream_category`` | ``str`` | Override the event stream category name. |
    | ``database`` | ``str`` | The ``[databases.*]`` entry that persists it (default: ``"default"``). |
    | ``schema_name`` | ``str`` | The storage table/collection name. |
    | ``abstract`` | ``bool`` | The class cannot be instantiated when ``True`` (default: ``False``). |
    | ``auto_add_id_field`` | ``bool`` | Whether to auto-inject an ``id`` field (default: ``True``). |
    | ``indexes`` | ``tuple`` | ``Index`` declarations for the persistence layer (default: ``()``). |
    | ``limit`` | ``int`` | Default query result limit (default: ``100``). |
    | ``suppress_checks`` | ``tuple`` | Diagnostic codes ``protean check`` should not report for this aggregate. |
    | ``reserved`` | ``tuple[str, ...]`` | Field names that once existed and must never be reused. Removing a field from an event-sourced aggregate is safe only when its name is reserved. During replay, an assignment to a reserved name is dropped, and so is a call to its ``add_<name>``/``remove_<name>`` helper. Child entities those calls would have added are dropped with them. |
    """

    element_type: ClassVar[str] = DomainObjects.AGGREGATE

    # Version tracking (PrivateAttr)
    _version: int = PrivateAttr(default=-1)
    _next_version: int = PrivateAttr(default=0)
    _event_position: int = PrivateAttr(default=-1)

    # Temporal query marker — set when aggregate is loaded via
    # ``repo.get(id, at_version=...)`` or ``repo.get(id, as_of=...)``.
    # Temporal aggregates are read-only: ``raise_()`` will refuse new events.
    _is_temporal: bool = PrivateAttr(default=False)

    # Event sourcing maps (ClassVar — populated by factory)
    _projections: ClassVar[defaultdict[str, set[Any]]] = defaultdict(set)
    _events_cls_map: ClassVar[dict[str, Any]] = {}

    # Deprecated option names supplied at registration (e.g. the
    # ``is_event_sourced`` alias). Set by ``aggregate_factory`` and read by the
    # IR builder to emit ``DEPRECATED_OPTION`` diagnostics. Empty by default.
    _deprecated_options_used: ClassVar[tuple[str, ...]] = ()

    if TYPE_CHECKING:
        # Assigned per-subclass by the fact-event factory via
        # ``setattr(element_cls, "_fact_event_cls", event_cls)`` when the
        # aggregate opts into fact events; declared here only so static
        # checkers see the attribute.
        _fact_event_cls: ClassVar[type[BaseEvent]]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> typing.Self:
        if cls is BaseAggregate:
            raise NotSupportedError("BaseAggregate cannot be instantiated")
        return super().__new__(cls, *args, **kwargs)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("aggregate_cluster", None),
        ("auto_add_id_field", True),
        ("fact_events", False),
        ("indexes", ()),
        ("is_event_sourced", False),
        ("database", "default"),
        (
            "schema_name",
            DerivedDefault(lambda cls: inflection.underscore(cls.__name__)),
        ),
        (
            "stream_category",
            DerivedDefault(lambda cls: inflection.underscore(cls.__name__)),
        ),
        ("limit", 100),
        ("suppress_checks", ()),
        ("reserved", ()),
    ]

    _renamed_options: ClassVar[Mapping[str, str]] = {"provider": "database"}

    @override
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)

        # Event-Sourcing: per-subclass projection map and events class map
        cls._projections = defaultdict(set)
        cls._events_cls_map = {}

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        """Called by Pydantic AFTER model_fields are fully populated.

        Extends the parent hook to inject ``_version`` into
        ``__container_fields__`` so that it is persisted and round-tripped
        through the repository layer (needed for optimistic concurrency).
        """
        super().__pydantic_init_subclass__(**kwargs)

        fields_dict = getattr(cls, _FIELDS, {})
        fields_dict["_version"] = ResolvedField("_version", None, int)
        setattr(cls, _FIELDS, fields_dict)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Pop _version before Pydantic init (it's a PrivateAttr,
        # and extra="forbid" would reject it). Restore after construction.
        # Check both kwargs and positional dict args (template dict pattern).
        version = kwargs.pop("_version", None)
        if version is None:
            for arg in args:
                if isinstance(arg, dict) and "_version" in arg:
                    version = arg.pop("_version")
                    break
        if version is None:
            version = -1

        super().__init__(*args, **kwargs)

        # Restore _version from kwargs or default
        self._version = version

        # Set self as root and owner
        self._set_root_and_owner(self, self)

        # Increment version and set next version
        self._next_version = self._version + 1

    @override
    def raise_(self, event: Any) -> None:
        """Raise a domain event on this aggregate.

        Enriches the event with metadata (identity, stream, sequence,
        checksum) and appends it to ``self._events``.

        On an event-sourced aggregate, the event's ``@apply`` handler then
        runs. If any step raises (an enricher, the handler, or an invariant
        check around it), ``_events``, ``_version`` and ``_event_position``
        go back to their values from before the call and the error
        propagates. When an invariant check fails, ``atomic_change`` also
        undoes the field changes the handler made. When the handler raises
        its own error, its field changes stay.
        """
        # Guard: temporal aggregates are read-only
        if self._is_temporal:
            raise IncorrectUsageError(
                "Cannot raise events on a temporally-loaded aggregate. "
                "Temporal aggregates are read-only."
            )

        # Verify that event is associated with this aggregate
        if event.meta_.part_of != self.__class__:
            raise ConfigurationError(
                f"Event `{event.__class__.__name__}` is not associated with"
                f" aggregate `{self.__class__.__name__}`"
            )

        # Warn once per type when a deprecated event is raised.
        self._warn_if_deprecated(event.__class__)

        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        identifier = getattr(self, id_field_name) if id_field_name else None

        # Set Fact Event stream to be `<aggregate_stream_name>-fact`
        if event.__class__.meta_.is_fact_event:
            stream = f"{self.meta_.stream_category}-fact-{identifier}"
        else:
            stream = f"{self.meta_.stream_category}-{identifier}"

        # Anything below can raise: an enricher, the metadata build, the
        # @apply handler or an invariant check around it.
        mark = self._event_mark()
        try:
            self._record_event(event, stream)
        except BaseException:
            self._rewind_events(mark)
            raise

    def _event_mark(self) -> tuple[int, int, int]:
        """Record the event bookkeeping so ``_rewind_events`` can go back to it."""
        return len(self._events), self._version, self._event_position

    def _rewind_events(self, mark: tuple[int, int, int]) -> None:
        """Drop events raised since ``mark`` and restore the version counters."""
        events_count, self._version, self._event_position = mark
        del self._events[events_count:]

    def _record_event(self, event: Any, stream: str) -> None:
        """Enrich ``event`` with metadata and append it to ``_events``.

        On an event-sourced aggregate, also run the event's ``@apply``
        handler inside ``atomic_change``. ``raise_()`` undoes the counters
        and ``_events`` if this raises.
        """
        event_identity, sequence_id = _next_event_identity(self, event, stream)
        headers = _recorded_event_headers(event, stream, event_identity)

        envelope = MessageEnvelope.build(event.payload)

        domain_meta = DomainMeta(
            **{
                **event._metadata.domain.to_dict(),
                "stream_category": self.meta_.stream_category,
                "sequence_id": sequence_id,
                "asynchronous": current_domain.config["event_processing"]
                == Processing.ASYNC.value,
            }
        )

        metadata = Metadata(
            headers=headers,
            envelope=envelope,
            domain=domain_meta,
        )

        metadata = _run_event_enrichers(event, self, metadata)

        event_with_metadata = event.__class__(
            event.payload,
            _expected_version=self._event_position,
            _metadata=metadata,
        )

        # A fact event goes to its own stream and is appended without a
        # version check, so it does not move this stream's position.
        if not event.__class__.meta_.is_fact_event:
            self._event_position = self._event_position + 1
        self._events.append(event_with_metadata)

        # For ES aggregates, apply the event handler to mutate state in-place.
        # This makes @apply the single source of truth for state changes —
        # the same code path used during live processing and event replay.
        # We use atomic_change so that invariants are checked before and
        # after the handler runs, preserving the "always valid" guarantee.
        if self.meta_.is_event_sourced and not event.__class__.meta_.is_fact_event:
            with atomic_change(self):
                self._apply_handler(event_with_metadata)

    @staticmethod
    def _warn_if_deprecated(event_cls: type[BaseEvent]) -> None:
        """Emit a raise-time deprecation warning for a deprecated event.

        Routes through `protean._deprecation.warn_deprecated`. Fires at
        most once per event type per domain (tracked on the domain, which is
        fresh per run) to avoid log spam when the event is raised many times.
        Names the ``superseded_by`` replacement when one is declared.
        """
        deprecated = event_cls.meta_.deprecated
        if not deprecated:
            return

        warned = current_domain._deprecated_events_warned
        if event_cls in warned:
            return
        warned.add(event_cls)

        superseded_by = event_cls.meta_.superseded_by
        alternative = None
        if superseded_by is not None:
            successor = (
                superseded_by.__name__
                if isinstance(superseded_by, type)
                else superseded_by
            )
            alternative = f"Use `{successor}` instead."

        warn_deprecated(
            f"Event `{event_cls.__name__}`",
            removal=deprecated.get("removal"),
            alternative=alternative,
            stacklevel=3,
        )

    def _apply_handler(self, event: Any) -> None:
        """Invoke @apply handler(s) for an event without version management.

        Extracted from ``_apply()`` so that ``raise_()`` can call handlers
        during the live path without double-incrementing ``_version``.

        Every event raised by an ES aggregate MUST have a corresponding
        ``@apply`` handler. There is no silent fallback.
        """
        event_name = fqn(event.__class__)

        if event_name not in self._projections:
            raise IncorrectUsageError(
                f"No @apply handler registered for event `{event_name}` "
                f"in `{self.__class__.__name__}`"
            )

        for fn in self._projections[event_name]:
            fn(self, event)

    def _apply(self, event: Any) -> None:
        """Apply ``event`` during replay and increment ``_version`` by one.

        ``_replaying`` is set while the ``@apply`` handler runs. An assignment
        to a reserved name is then dropped instead of raising. So is a call to
        the ``add_<name>`` or ``remove_<name>`` helper of a reserved
        association, along with any child entities it would have added.
        ``get_one_from_<name>`` and ``filter_<name>`` still raise. The live
        ``raise_`` path does not set the flag, so a live write or helper call
        on a reserved name still raises.

        ``_replaying`` gets its previous value back when the handler returns
        or raises, so a nested ``_apply`` leaves the outer handler in replay
        mode.

        Raises:
            IncorrectUsageError: No ``@apply`` handler is registered for the
                event's class.
        """
        previous = self._replaying
        self._replaying = True
        try:
            self._apply_handler(event)
        finally:
            self._replaying = previous
        self._version += 1

    if not TYPE_CHECKING:  # pragma: no branch
        # Kept out of static checkers' view, like Pydantic's own
        # ``__getattr__``: a visible override would let mypy and pyright accept
        # any attribute name on every aggregate.
        def __getattr__(self, name: str) -> Any:
            # Python calls this only after normal lookup fails, so live fields
            # and the ``add_``/``remove_`` helpers bound for a real association
            # never reach it. Pydantic private attributes (``_version``,
            # ``_state``, ``_replaying``) do reach it on every read, so the
            # prefix check comes first to keep that path cheap.
            #
            # During replay only, the ``add_<name>`` and ``remove_<name>``
            # helpers of a reserved (removed) association become no-ops, much
            # as ``__setattr__`` drops an assignment to a reserved name. Child
            # entities those calls would have added are dropped with them.
            # ``get_one_from_``/``filter_`` still raise: a handler that reads a
            # removed collection depends on it. A method the class itself
            # defines under such a name is found by normal lookup and still
            # runs.
            #
            # The replay flag is read straight from the private-attribute dict,
            # not through ``getattr``, so a half-built instance (no
            # ``__pydantic_private__`` yet) cannot recurse back in here.
            if name.startswith(("add_", "remove_")):
                try:
                    private = object.__getattribute__(self, "__pydantic_private__")
                except AttributeError:
                    private = None
                if private and private.get("_replaying", False):
                    rest = name.partition("_")[2]
                    if rest in type(self).meta_.reserved:
                        return _dropped_helper
            return super().__getattr__(name)

    @classmethod
    def _create_for_reconstitution(cls) -> typing.Self:
        """Create a blank aggregate for event replay, bypassing field validation.

        Uses ``__new__`` to skip ``__init__`` entirely (no Pydantic validation,
        no required field checks).  Sets up internal plumbing so that
        ``@apply`` handlers can mutate fields via normal ``__setattr__``.

        Follows the same pattern as ``BaseEntity.__deepcopy__`` (entity.py).
        """

        aggregate = cls.__new__(cls)

        # --- Pydantic internals (same pattern as __deepcopy__) ---
        object.__setattr__(aggregate, "__dict__", {})
        object.__setattr__(aggregate, "__pydantic_extra__", None)
        object.__setattr__(aggregate, "__pydantic_fields_set__", set())

        # --- Private attributes with defaults ---
        private = {
            "_version": -1,
            "_next_version": 0,
            "_event_position": -1,
            "_is_temporal": False,
            "_initialized": False,
            "_state": _EntityState(),
            "_root": None,
            "_owner": None,
            "_temp_cache": AssociationCache(),
            "_events": [],
            "_disable_invariant_checks": True,  # Suppress during replay
            "_atomic_snapshots": [],
            "_replaying": False,  # Set True per-event by `_apply`
            "_invariants": defaultdict(dict),
        }
        object.__setattr__(aggregate, "__pydantic_private__", private)

        aggregate._root = aggregate
        aggregate._owner = aggregate

        # --- Initialize all model fields to None ---
        for fname in cls.model_fields:
            aggregate.__dict__[fname] = None  # pyright: ignore[reportIndexIssue]

        # --- Initialize VO shadow fields ---
        # ``value_object_fields`` filters on ``ValueObject`` at runtime, so each
        # field carries ``get_shadow_fields``; narrow the generic ``Field`` type.
        for vo_field in value_object_fields(cls).values():
            for _, shadow_field in cast(ValueObject, vo_field).get_shadow_fields():
                # ``attribute_name`` is ``str | None`` on the base field but is
                # always resolved to a concrete name by reconstitution time.
                assert shadow_field.attribute_name is not None
                aggregate.__dict__[shadow_field.attribute_name] = None  # pyright: ignore[reportIndexIssue]

        # --- Initialize Reference shadow fields ---
        # ``reference_fields`` filters on ``Reference`` at runtime, so each field
        # carries ``get_shadow_field``; narrow the generic ``Field`` type.
        for ref_field in reference_fields(cls).values():
            shadow_name, _ = cast(Reference, ref_field).get_shadow_field()
            # ``shadow_name`` is ``str | None`` but always resolved for a bound
            # reference field, so this assert never fires at runtime.
            assert shadow_name is not None
            aggregate.__dict__[shadow_name] = None  # pyright: ignore[reportIndexIssue]

        # --- Setup association pseudo-methods (add_*, remove_*, etc.) ---
        for field_name, field_obj in association_fields(cls).items():
            if isinstance(field_obj, HasMany):
                setattr(
                    aggregate,
                    f"add_{field_name}",
                    partial(aggregate._change_association, field_name, field_obj.add),
                )
                setattr(
                    aggregate,
                    f"remove_{field_name}",
                    partial(
                        aggregate._change_association, field_name, field_obj.remove
                    ),
                )
                setattr(
                    aggregate,
                    f"get_one_from_{field_name}",
                    partial(field_obj.get, aggregate),
                )
                setattr(
                    aggregate,
                    f"filter_{field_name}",
                    partial(field_obj.filter, aggregate),
                )

        # --- Discover invariants from MRO ---
        aggregate._discover_invariants()

        aggregate._initialized = True
        return aggregate

    @classmethod
    def _create_new(cls, **identity_kwargs: Any) -> typing.Self:
        """Create a new ES aggregate with auto-generated identity.

        Used by factory methods.  All state beyond identity will be
        established by the creation event's ``@apply`` handler via
        ``raise_()``.

        This avoids the need to pass every required field to the constructor
        just to satisfy Pydantic validation. Only identity is needed::

            order = Order._create_new()
            order.raise_(OrderCreated(order_id=str(order.id), ...))
        """
        aggregate = cls._create_for_reconstitution()
        aggregate._disable_invariant_checks = False  # Enable for live path

        # Set identity — either from kwargs or auto-generate
        id_field_name = getattr(cls, _ID_FIELD_NAME)
        if id_field_name in identity_kwargs:
            aggregate.__dict__[id_field_name] = identity_kwargs[id_field_name]  # pyright: ignore[reportIndexIssue]
        else:
            aggregate.__dict__[id_field_name] = _generate_identity()  # pyright: ignore[reportIndexIssue]

        return aggregate

    @classmethod
    def from_events(cls, events: list[Any]) -> typing.Self:
        """Event-Sourcing: reconstruct an aggregate from a list of events.

        Creates a blank aggregate via ``_create_for_reconstitution()`` and
        applies all events uniformly through ``_apply()``.  The first event's
        ``@apply`` handler must set ALL fields including identity.

        Raises:
            IncorrectUsageError: If ``events`` is empty. An aggregate cannot
                be reconstructed without at least one event.
        """
        if not events:
            raise IncorrectUsageError(
                f"Cannot reconstitute `{cls.__name__}` from an empty event list"
            )

        aggregate = cls._create_for_reconstitution()

        for event in events:
            aggregate._apply(event)

        aggregate._disable_invariant_checks = False
        return aggregate


# ---------------------------------------------------------------------------
# Fact Event Conversion
# ---------------------------------------------------------------------------
def element_to_fact_event(element_cls: type[Any]) -> Any:
    """Convert an Element to a Fact Event.

    This is a helper function to convert an Element to a Fact Event. Fact Events are used to
    store the state of an Aggregate Element at a point in time. This function is used during
    domain initialization to detect aggregates that have registered for fact events generation.

    Associations are converted to Value Objects:
    1. A `HasOne` association is replaced with a Value Object.
    2. A `HasMany` association is replaced with a List of Value Objects.

    The target class of associations is constructed as the Value Object.
    """
    return _pydantic_element_to_fact_event(element_cls)


def _pydantic_element_to_fact_event(element_cls: type[Any]) -> Any:
    """Pydantic path: create fact events using Pydantic annotations and BaseModel.

    Returns either a ``ValueObject`` field descriptor (entity path) or a
    dynamically-built ``type[BaseEvent]`` (aggregate path).  Typed ``Any``
    because both branches flow through the untyped ``ValueObject`` field
    factory / dynamic ``type()`` construction.
    """
    if element_cls.element_type == DomainObjects.ENTITY:
        # Entity → Value Object: delegate to the shared utility
        vo_cls = value_object_from_entity(element_cls)
        return ValueObject(value_object_cls=vo_cls)

    # Aggregate → Fact Event
    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {}
    association_descriptors: dict[str, ValueObject | ValueObjectList] = {}
    model_field_info = getattr(element_cls, "model_fields", {})

    for key, value in fields(element_cls).items():
        # Skip internal fields (e.g. _version) — Pydantic treats _ prefix as private
        if isinstance(value, Reference) or key.startswith("_"):
            continue

        if isinstance(value, (HasOne, HasMany)):
            association_descriptors[key] = _fact_event_association(
                key, value, annotations, namespace
            )

        elif isinstance(value, ValueObject):
            # Legacy-style VO descriptor in a Pydantic element. ``value_object_cls``
            # is typed ``type[BaseValueObject] | str`` because it carries a
            # string reference during registration; it is the resolved class
            # at fact-event build time.
            assert not isinstance(value.value_object_cls, str)
            annotations[key] = value.value_object_cls | None
            namespace[key] = None
            association_descriptors[key] = value

        elif isinstance(value, ResolvedField):
            # Regular Pydantic model field. Every built-in field has a native
            # schema, so its metadata (length bounds, sanitize) is
            # intentionally left off the fact event field.
            finfo = model_field_info.get(key)
            if finfo:
                _project_resolved_field(key, value, finfo, annotations, namespace)

    ns = {"__annotations__": annotations, **namespace}
    event_cls = type(
        f"{element_cls.__name__}FactEvent",
        (BaseEvent,),
        ns,
    )

    # Inject association descriptors into __container_fields__
    cf = getattr(event_cls, _FIELDS, {})
    cf.update(association_descriptors)
    setattr(event_cls, _FIELDS, cf)

    # Store the fact event class as part of the aggregate itself
    element_cls._fact_event_cls = event_cls

    # Return the fact event class to be registered with the domain
    return event_cls


def _fact_event_association(
    key: str,
    value: HasOne | HasMany,
    annotations: dict[str, Any],
    namespace: dict[str, Any],
) -> ValueObject | ValueObjectList:
    """Add a fact event field for a ``HasOne`` or ``HasMany`` association.

    The associated entity becomes a value object. Adds the field's annotation
    and default to ``annotations`` and ``namespace`` and returns the
    descriptor the fact event records for it.
    """
    # ``to_cls`` is typed ``str | type`` because associations carry a string
    # reference during registration; by the time fact events are built
    # (domain init, post-resolution) it is always the resolved target class.
    assert not isinstance(value.to_cls, str)
    result = element_to_fact_event(value.to_cls)
    vo_descriptor = (
        result
        if isinstance(result, ValueObject)
        else ValueObject(value_object_cls=result)
    )
    vo_cls = vo_descriptor.value_object_cls
    # The descriptor was built from a resolved class, never a string reference.
    assert not isinstance(vo_cls, str)

    if isinstance(value, HasOne):
        annotations[key] = vo_cls | None
        namespace[key] = None
        return vo_descriptor

    list_descriptor = ValueObjectList(content_type=vo_descriptor)
    # Dynamic generic alias built from a runtime-derived VO class for
    # Pydantic's annotations; mypy cannot treat a variable as a type here.
    annotations[key] = list[vo_cls]  # type: ignore[valid-type]
    namespace[key] = PydanticField(default_factory=list)
    return list_descriptor


_T = TypeVar("_T")


def aggregate_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Factory method to create an aggregate class.

    This method is used to create an aggregate class. It is called during domain registration.
    """
    alias_used = _normalize_aggregate_opts(opts)

    # Always route to Pydantic base
    base_cls = BaseAggregate

    # Derive the aggregate class from the base aggregate class
    element_cls = _derive_element_class(element_cls, base_cls, **opts)

    # The derived class is always a ``BaseAggregate`` subclass at runtime;
    # narrow the unbound ``type[_T]`` typevar so the injected class attributes
    # (``_invariants``, ``meta_``, ``_projections``, ``_events_cls_map``) are
    # visible to both type checkers.
    aggregate_cls = cast("type[BaseAggregate]", element_cls)

    # Record the deprecated alias usage for the `DEPRECATED_OPTION` check
    # diagnostic. Set on the derived class (which `derive_element_class` may
    # have rebuilt) so the IR builder can read it off the registry. Always
    # assign — the same class object can be re-registered (e.g. shared across
    # bounded contexts) with the canonical spelling, and a stale marker would
    # make `check()` falsely flag already-migrated code.
    aggregate_cls._deprecated_options_used = ("is_event_sourced",) if alias_used else ()

    _normalize_reserved_names(aggregate_cls)

    _register_invariants(aggregate_cls)

    # Set stream category to be `domain_name::aggregate_name`
    aggregate_cls.meta_.stream_category = (
        f"{domain.normalized_name}::{aggregate_cls.meta_.stream_category}"
    )

    # Event-Sourcing Functionality
    _register_apply_handlers(aggregate_cls)

    return element_cls


def _normalize_aggregate_opts(opts: dict[str, Any]) -> bool:
    """Normalize the ``limit`` and ``event_sourced`` options in place.

    Returns whether the deprecated ``is_event_sourced`` alias was used.
    """
    # If opts has a `limit` key and it is negative, set it to None
    if "limit" in opts and opts["limit"] is not None and opts["limit"] < 0:
        opts["limit"] = None

    # Normalize the `event_sourced` boolean option. The internal storage key is
    # `is_event_sourced`; `event_sourced` is the canonical user-facing spelling
    # and `is_event_sourced` is a deprecated alias. Both the `@domain.aggregate`
    # decorator and `domain.register` route through this factory, so both
    # entry points get the alias handling.
    alias_used = "is_event_sourced" in opts
    if alias_used:
        warn_from_registry(
            "is_event_sourced_alias",
            "`is_event_sourced`",
            stacklevel=external_stacklevel(),
        )
    if "event_sourced" in opts:
        # Canonical wins if both are supplied.
        opts["is_event_sourced"] = opts.pop("event_sourced")
    if "is_event_sourced" in opts:
        # Coerce to the documented `bool` contract so a value like `None` does
        # not leak onto `meta_`/the IR wire node (and suppress the default).
        opts["is_event_sourced"] = bool(opts["is_event_sourced"])

    return alias_used


def _normalize_reserved_names(aggregate_cls: type["BaseAggregate"]) -> None:
    """Store the aggregate's ``reserved`` option as a tuple of field names.

    Raises:
        IncorrectUsageError: When a reserved name is not a string, cannot be a
            field name, or is declared as a live field.
    """
    # Normalize the `reserved` option to a tuple of field names and forbid
    # reusing any of them for a live field. `reserved` names fields that once
    # existed and must never be declared again; replay drops assignments to
    # them and calls to their `add_`/`remove_` helpers (see `_apply`,
    # `BaseEntity.__setattr__` and `BaseAggregate.__getattr__`).
    reserved = aggregate_cls.meta_.reserved
    if isinstance(reserved, str):
        reserved = (reserved,)
    else:
        try:
            reserved = tuple(reserved)
        except TypeError:
            # A scalar like `reserved=123` or `reserved=None` is not iterable.
            # Wrap it so the string check below reports it the same way as a
            # non-string element, instead of leaking a raw `TypeError`.
            reserved = (reserved,)
    if not all(isinstance(name, str) for name in reserved):
        raise IncorrectUsageError(
            f"`reserved` on aggregate `{aggregate_cls.__name__}` must be field "
            f"names (strings)"
        )

    # A reserved name stands for a field that once existed, so it has to look
    # like a field name. An empty or private name never can, and reserving a
    # private one would make `__setattr__` swallow writes to Protean's own
    # internals: reserving `_replaying` would drop the `finally` reset in
    # `_apply` and leave the aggregate stuck in replay mode forever.
    unusable = [
        name for name in reserved if name.startswith("_") or not name.isidentifier()
    ]
    if unusable:
        raise IncorrectUsageError(
            f"Name(s) {sorted(unusable)} in `reserved` on aggregate "
            f"`{aggregate_cls.__name__}` are not field names; a reserved name "
            f"must be the name of a field that once existed"
        )

    aggregate_cls.meta_.reserved = reserved

    # Scan `declared_fields`, not `model_fields`: value-object and association
    # fields (HasMany/HasOne/Reference) live only in the former, so scanning
    # `model_fields` would miss them and let a live VO or association silently
    # collide with a reserved name (dropped on every replay).
    collisions = [name for name in declared_fields(aggregate_cls) if name in reserved]
    if collisions:
        raise IncorrectUsageError(
            f"Field(s) {sorted(collisions)} on aggregate "
            f"`{aggregate_cls.__name__}` reuse a reserved name; a reserved name "
            f"can never be declared again as a field"
        )


def _register_invariants(aggregate_cls: type["BaseAggregate"]) -> None:
    """Record every method marked ``@invariant`` in the aggregate's MRO."""
    for klass in aggregate_cls.__mro__:
        for method_name, method in vars(klass).items():
            if (
                not (method_name.startswith("__") and method_name.endswith("__"))
                and callable(method)
                and hasattr(method, "_invariant")
            ):
                aggregate_cls._invariants[method._invariant][method_name] = method


def _register_apply_handlers(aggregate_cls: type["BaseAggregate"]) -> None:
    """Map each event class to the aggregate's ``@apply`` methods for it."""
    for klass in aggregate_cls.__mro__:
        for method_name, method in vars(klass).items():
            if (
                not (method_name.startswith("__") and method_name.endswith("__"))
                and callable(method)
                and hasattr(method, "_event_cls")
            ):
                event_cls = method._event_cls
                aggregate_cls._projections[fqn(event_cls)].add(method)
                aggregate_cls._events_cls_map[fqn(event_cls)] = event_cls


class atomic_change:
    """Context manager to temporarily disable invariant checks on aggregate.

    Also validates each status field's overall start-to-end transition on
    exit, so batched mutations (and ``@apply`` handlers in ES aggregates) are
    validated as a single logical transition.

    When the checks on exit fail, the aggregate, its child entities, and the
    children linked inside the block go back to their state from block entry.
    Events raised inside the block are discarded, and ``_version`` and
    ``_event_position`` go back to their values from block entry.
    An exception raised by the block body does not undo the block's changes.
    """

    #: Whether entering the block runs the aggregate's ``@invariant.pre`` checks.
    _run_precheck: ClassVar[bool] = True

    def __init__(self, aggregate: Any) -> None:
        self.aggregate = aggregate
        self._entity_snapshots: list[_EntitySnapshot] = []
        self._event_mark: tuple[int, int, int] = (0, 0, 0)
        self._checks_were_disabled = False

    def __enter__(self) -> None:
        if self._run_precheck:
            self.aggregate._precheck()
        self._entity_snapshots = self._take_snapshots()
        self.aggregate._atomic_snapshots.append(self._entity_snapshots)
        self._event_mark = self.aggregate._event_mark()
        # An enclosing block, such as the one around an ``@apply`` handler
        # that raises another event, has already turned checks off. This
        # block must leave them off on exit, so the enclosing block's own exit
        # check can still fail and undo the whole block.
        self._checks_were_disabled = self.aggregate._disable_invariant_checks
        self.aggregate._disable_invariant_checks = True

    def _take_snapshots(self) -> list[_EntitySnapshot]:
        """Snapshot what the block can change: the aggregate and its children.

        The aggregate's own snapshot comes first.
        """
        return _snapshot_entity_trees([self.aggregate])

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        # Re-enable invariant checks for this block's own exit validation
        self.aggregate._disable_invariant_checks = False
        self.aggregate._atomic_snapshots.pop()

        # Validate status transitions (start -> end) before post-invariants.
        # Only validate when no exception is being propagated.
        # Only a failed check on exit undoes the block. An exception raised by
        # the block body leaves its changes in place.
        try:
            if exc_type is None:
                self._validate_status_transitions()

            self.aggregate._postcheck()
        except BaseException:
            _restore_entities(self._entity_snapshots)
            # Events raised inside the block describe changes that were just
            # undone, so they go too.
            self.aggregate._rewind_events(self._event_mark)
            raise
        finally:
            self.aggregate._disable_invariant_checks = self._checks_were_disabled

    def _validate_status_transitions(self) -> None:
        """Validate start-to-end status transitions within the atomic block."""
        fields_dict = getattr(self.aggregate.__class__, _FIELDS, {})
        # The first entry snapshot is the aggregate's own, taken on entry.
        start_values = self._entity_snapshots[0].values

        for fname, fobj in fields_dict.items():
            if not isinstance(fobj, ResolvedField) or not fobj.transitions:
                continue

            start_value = start_values.get(fname)
            end_value = getattr(self.aggregate, fname, None)

            start = start_value.value if isinstance(start_value, Enum) else start_value
            end = end_value.value if isinstance(end_value, Enum) else end_value

            if start == end or start is None:
                continue

            transitions = fobj.transitions

            if start not in transitions:
                raise ValidationError(
                    {
                        fname: [
                            (
                                f"Invalid status transition from '{start}'. "
                                f"'{start}' is a terminal state with no "
                                "allowed transitions"
                            )
                        ]
                    }
                )

            allowed = transitions[start]
            if end not in allowed:
                allowed_str = ", ".join(allowed)
                raise ValidationError(
                    {
                        fname: [
                            (
                                f"Invalid status transition from '{start}' "
                                f"to '{end}'. "
                                f"Allowed transitions: {allowed_str}"
                            )
                        ]
                    }
                )


class _pre_persist_change(atomic_change):
    """The block ``DAO.save`` runs each pre-persist hook in.

    An ``auto_now`` stamp or an enricher's audit field is not a business
    change, so the ``@invariant.pre`` checks, which guard a business change
    against the current state, do not run on entry. The exit checks run as in
    ``atomic_change``. When they fail, or when the hook itself raises, the
    hook's writes are undone. A ``ValidationError`` gets ``location`` naming
    the hook, because the aggregate was valid before the hook ran. One the
    hook raised keeps a ``location`` it already has.

    When the hook raises, the exit checks are skipped, so a check on its
    half-finished writes cannot hide the hook's own exception.

    With ``defer_checks``, used inside a caller's own ``atomic_change`` block,
    a raising hook is still undone, but the exit checks do not run. The
    caller's block checks the final state on its exit.
    """

    _run_precheck = False

    def __init__(
        self,
        aggregate: "BaseAggregate",
        location: str,
        *,
        writes_only: BaseEntity | None = None,
        defer_checks: bool = False,
    ) -> None:
        """``writes_only`` names the one entity the hook writes to.

        The ``auto_now`` stamp writes fields of a single entity, so the block
        snapshots only the aggregate and that entity. Without it the whole
        tree is snapshotted, since an enricher can change any child.
        """
        super().__init__(aggregate)
        self._location = location
        self._writes_only = writes_only
        self._defer_checks = defer_checks

    @override
    def _take_snapshots(self) -> list[_EntitySnapshot]:
        if self._writes_only is None:
            return super()._take_snapshots()
        snapshots = [_snapshot_entity(self.aggregate)]
        if self._writes_only is not self.aggregate:
            snapshots.append(_snapshot_entity(self._writes_only))
        return snapshots

    @override
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_val is not None:
            self.aggregate._atomic_snapshots.pop()
            self.aggregate._disable_invariant_checks = self._checks_were_disabled
            _restore_entities(self._entity_snapshots)
            self.aggregate._rewind_events(self._event_mark)
            # A location the hook set on its own error is more specific.
            if isinstance(exc_val, ValidationError) and exc_val.location is None:
                exc_val.location = self._location
            return
        if self._defer_checks:
            self.aggregate._atomic_snapshots.pop()
            self.aggregate._disable_invariant_checks = self._checks_were_disabled
            return
        try:
            super().__exit__(None, None, None)
        except ValidationError as exc:
            exc.location = self._location
            raise


_F = TypeVar("_F", bound=typing.Callable[..., None])


def apply(fn: _F) -> _F:
    """Decorator to mark event-application methods on Event-Sourced Aggregates.

    Each ``@apply`` method handles one event type and mutates aggregate state
    accordingly.  The method must accept a single argument annotated with the
    event class::

        @apply
        def deposited(self, event: Deposited) -> None:
            self.balance += event.amount
    """

    if len(typing.get_type_hints(fn)) > 2:
        raise IncorrectUsageError(
            f"Handler method `{fn.__name__}` has incorrect number of arguments"
        )

    try:
        _event_cls = next(
            iter(
                {
                    value
                    for value in typing.get_type_hints(fn).values()
                    if inspect.isclass(value) and issubclass(value, BaseEvent)
                }
            )
        )
    except StopIteration:
        raise IncorrectUsageError(
            f"Apply method `{fn.__name__}` should accept an argument annotated with the Event class"
        ) from None

    @functools.wraps(fn)
    def wrapper(*args: Any) -> None:
        fn(*args)

    setattr(wrapper, "_event_cls", _event_cls)

    return wrapper  # type: ignore[return-value]

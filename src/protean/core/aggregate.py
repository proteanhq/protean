"""The aggregate base class, its factory, the ``atomic_change`` block and the ``@apply`` decorator."""

import functools
import inspect
import logging
import typing
import weakref
from collections import defaultdict
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from enum import Enum
from types import TracebackType
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, cast, override
from uuid import UUID

from pydantic import BaseModel as PydanticBaseModel
from pydantic import Field as PydanticField
from pydantic import PrivateAttr, create_model
from pydantic import ValidationError as PydanticValidationError

from protean._deprecation import warn_deprecated
from protean.core._replay import (
    checked_values,
    fields_left_none,
    holds_starting_state,
    starting_values,
)
from protean.core.entity import (
    BaseEntity,
    _add_to_open_writes,
    _ApplyRun,
    _bind_association_methods,
    _bind_reference_shadows,
    _EntitySnapshot,
    _EntityState,
    _EventMark,
    _init_reference_shadows,
    _restore_entities,
    _rewind_stamps,
    _snapshot_entity,
    _snapshot_entity_trees,
    _stamp_mark,
    _undo_joins_on_failure,
    applying,
)
from protean.core.event import BaseEvent
from protean.core.index import refuse_unbounded_key_strings, reject_raw_indexes
from protean.core.value_object import (
    _project_resolved_field,
    _projected_info,
    _Projection,
    value_object_from_entity,
)
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, HasOne, Reference, ValueObject
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import _DescriptorRefusesDict
from protean.fields.resolved import (
    ResolvedField,
    generated_identity_overflow,
    identity_value,
    pydantic_errors_and_codes,
)
from protean.fields.spec import field_text, time_role_fields
from protean.fields.tempdata import AssociationCache
from protean.fields.tracked import bind_fields
from protean.utils import (
    DomainObjects,
    Processing,
    _derive_element_class,
    _generate_identity,
    _refuse_positional,
    _register_invariants,
    fqn,
    inflection,
)
from protean.utils.class_form import (
    COPIED_FROM,
    FRAMEWORK_BUILT,
    check_held,
    fields_by_validator,
)
from protean.utils.container import SCHEMA_NAME_MOVED, DerivedDefault
from protean.utils.eventing import DomainMeta, MessageEnvelope, MessageHeaders, Metadata
from protean.utils.from_dict import build_from_dict
from protean.utils.globals import current_domain
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    declared_fields,
    fields,
)
from protean.utils.telemetry import inject_traceparent_from_context

if TYPE_CHECKING:
    from protean.core.index import Index
    from protean.domain import Domain

logger = logging.getLogger(__name__)


_IDENTITY_VALIDATORS: weakref.WeakKeyDictionary[type, type[PydanticBaseModel]] = (
    weakref.WeakKeyDictionary()
)


def _identity_validator(
    cls: type["BaseAggregate"], id_field_name: str
) -> type[PydanticBaseModel]:
    """Return a model that validates *cls*'s identifier field alone, built once per class."""
    model = _IDENTITY_VALIDATORS.get(cls)
    if model is None:
        field_info = cls.model_fields[id_field_name]
        annotation: Any = field_info.annotation
        if field_info.metadata:
            annotation = Annotated[annotation, *field_info.metadata]
        # The field keeps its name, so a Pydantic error locates on it and
        # takes the field's ``error_messages`` text.
        definitions: dict[str, Any] = {id_field_name: (annotation, ...)}
        model = create_model(f"{cls.__name__}Identity", **definitions)
        _IDENTITY_VALIDATORS[cls] = model
    return model


def _refuse_pydantic_hooks_on_identity(
    cls: type["BaseAggregate"], id_field_name: str
) -> None:
    """Raise when *cls* has a Pydantic validator on its identifier, or a ``model_config`` that differs from Protean's.

    Raises:
        IncorrectUsageError: A ``@field_validator`` or ``@validator`` of *cls*
            names the identifier or ``"*"``, or the ``model_config`` of *cls*
            differs from the one ``BaseAggregate`` sets.
    """
    causes = [
        f"its Pydantic validator `{name}` applies to `{id_field_name}`"
        for name, names in fields_by_validator(cls).items()
        if id_field_name in names or "*" in names
    ]
    if cls.model_config != BaseAggregate.model_config:
        causes.append("its `model_config` differs from the one Protean sets")
    if not causes:
        return

    raise IncorrectUsageError(
        f"`{cls.__name__}._create_new()` cannot set the identity, because "
        f"{' and '.join(causes)}. "
        f"`_create_new()` does not run Pydantic validators or `model_config` on "
        f"the identity. Remove every validator and setting named here. To "
        f"check the identity, declare the identifier with "
        f"`field(validators=[...])`, or with "
        f"`auto(identifier=True, validators=[...])` if Protean generates it. To "
        f"change it, normalize it in a factory method before you pass it to "
        f"`_create_new()`."
    )


def _takes_identity_from_caller(cls: type["BaseAggregate"], id_field_name: str) -> bool:
    """Return whether *cls* declares its identifier with ``field(identifier=True)``.

    Only a spec that ``field()`` builds from an annotation records whether the
    annotation accepts ``None``, and an ``auto()`` spec marks itself.
    """
    spec = getattr(cls, "__protean_field_meta__", {}).get(id_field_name)
    return (
        spec is not None and spec._accepts_none is not None and not spec._annotated_auto
    )


def _dropped_helper(*args: Any, **kwargs: Any) -> None:
    """Accept any arguments and do nothing, in place of a reserved association's helper during replay."""
    return


class _DroppedChildList:
    """Stand in for a reserved name during replay, and drop the list calls that change it.

    ``append``, ``extend``, ``+=``, ``remove``, ``pop``, ``clear`` and ``del``
    do nothing.

    Raises:
        AttributeError: An ``@apply`` method reads, compares, copies or reorders
            the list, or uses it as an operand.
    """

    __slots__ = ("_name",)

    def __init__(self, aggregate_cls: type, name: str) -> None:
        self._name = f"{aggregate_cls.__name__}.{name}"

    append = extend = remove = pop = clear = staticmethod(_dropped_helper)
    __delitem__ = staticmethod(_dropped_helper)

    def __iadd__(self, items: Any) -> typing.Self:
        return self

    def _refuse(self, *args: Any, **kwargs: Any) -> Any:
        raise AttributeError(
            f"`{self._name}` is a reserved name with no value. During replay, an "
            f"`@apply` method can only call `append`, `extend`, `+=`, `remove`, "
            f"`pop`, `clear` or `del` on it, or assign it."
        )

    def __getattr__(self, name: str) -> Any:
        return self._refuse()

    # Python looks these up on the class, so ``__getattr__`` never sees them.
    def __add__(self, other: Any) -> Any:
        return self._refuse()

    __iter__ = __reversed__ = __len__ = __contains__ = _refuse
    __getitem__ = __setitem__ = __call__ = _refuse
    __bool__ = __int__ = __float__ = __index__ = __str__ = _refuse
    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = __hash__ = _refuse
    __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _refuse
    __truediv__ = __rtruediv__ = __floordiv__ = __rfloordiv__ = _refuse
    __mod__ = __rmod__ = __divmod__ = __rdivmod__ = __pow__ = __rpow__ = _refuse
    __matmul__ = __rmatmul__ = __lshift__ = __rlshift__ = _refuse
    __rshift__ = __rrshift__ = __xor__ = __rxor__ = _refuse
    __or__ = __ror__ = __and__ = __rand__ = _refuse
    __neg__ = __pos__ = __abs__ = __invert__ = _refuse
    __round__ = __trunc__ = __floor__ = __ceil__ = __complex__ = _refuse
    __format__ = __bytes__ = __copy__ = __deepcopy__ = __reduce_ex__ = _refuse
    __enter__ = __exit__ = __aenter__ = __aexit__ = _refuse
    __next__ = __await__ = __aiter__ = __anext__ = _refuse


def _next_event_identity(
    aggregate: "BaseAggregate", event: Any, stream: str
) -> tuple[str, str]:
    """Return the ``(message id, sequence id)`` pair for an event the aggregate raises.

    On an event-sourced aggregate, a non-fact event first moves ``_version``
    up by one, and both ids come from the new version. Otherwise both ids
    combine the aggregate version with the next event number in ``_events``.
    """
    if aggregate.meta_.is_event_sourced:
        if not event.__class__.meta_.is_fact_event:
            aggregate._version += 1

        return f"{stream}-{aggregate._version}", f"{aggregate._version}"

    aggregate_version = max(aggregate._version, aggregate._next_version)
    event_number = _next_event_number(aggregate, aggregate_version)
    return (
        f"{stream}-{aggregate_version}.{event_number}",
        f"{aggregate_version}.{event_number}",
    )


def _next_event_number(aggregate: "BaseAggregate", aggregate_version: int) -> int:
    """Return the number after every number ``_events`` holds for ``aggregate_version``."""
    # A rollback removes a fact event from ``_events``, so the count alone
    # could give a later event the number of an event raised after the fact
    # event.
    numbers = [len(aggregate._events)]
    for event in aggregate._events:
        version, _, number = (event._metadata.domain.sequence_id or "").partition(".")
        if version == str(aggregate_version) and number.isdigit():
            numbers.append(int(number))
    return max(numbers) + 1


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
    with _held_identity_shown(aggregate):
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


def _identity_of(aggregate: "BaseAggregate") -> Any:
    """Return the identity of ``aggregate``, or ``None`` when its class declares no identifier."""
    name = getattr(type(aggregate), _ID_FIELD_NAME, None)
    return aggregate.__dict__.get(name) if name else None


@contextmanager
def _held_identity_shown(aggregate: "BaseAggregate") -> Iterator[None]:
    """Show the held identity while the first event's handler has not assigned the identifier."""
    name = getattr(type(aggregate), _ID_FIELD_NAME, None)
    if (
        name is None
        or aggregate._held_identity is None
        or _identity_of(aggregate) is not None
    ):
        yield
        return
    aggregate.__dict__[name] = aggregate._held_identity
    try:
        yield
    finally:
        aggregate.__dict__[name] = None


class BaseAggregate(BaseEntity):
    """Base class for aggregate roots, which own a cluster of domain objects.

    An aggregate enforces the consistency rules of its cluster and marks a
    transaction boundary. It is an entity that also carries a version for
    optimistic concurrency and raises the domain events of its cluster. An
    event-sourced aggregate rebuilds its state from those events. The
    Aggregates guide covers usage.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other aggregates, and creating an instance raises ``NotSupportedError``. |
    | ``auto_add_id_field`` | ``bool`` | ``True`` | Whether Protean adds an ``id`` identity field when no field sets ``identifier=True``. |
    | ``fact_events`` | ``bool`` | ``False`` | When ``True``, a save raises a fact event that carries the aggregate's full state. An event-sourced aggregate gets one on each save with new events. A state-stored aggregate gets one when it is new, or when its fields or child entities changed. A state-stored save with only pending events raises none, unless an earlier save of the same object stored its row and failed before it raised the fact event. |
    | ``indexes`` | ``tuple`` of ``Index`` | ``()`` | Indexes the persistence layer creates for the aggregate's table. A raw SQL index from ``Index.from_sql`` raises ``IncorrectUsageError``, because it belongs in a database model's ``indexes``. |
    | ``event_sourced`` | ``bool`` | ``False`` | When ``True``, Protean stores the aggregate as its events and rebuilds its state by replaying them. |
    | ``database`` | ``str`` | ``"default"`` | The ``[databases.*]`` entry that persists the aggregate. |
    | ``schema_name`` | ``str`` | Class name in snake case | The table or collection name Protean derives and stores on ``meta_``. A database model's ``schema_name`` sets the table name, and passing ``schema_name`` here raises ``ConfigurationError``. |
    | ``stream_category`` | ``str`` | Class name in snake case | The stream category of the aggregate's events and commands. Registration adds the ``<domain name>::`` prefix. |
    | ``limit`` | ``int`` | ``100`` | The number of records a query returns when it sets no limit. ``None`` or a negative value removes the limit. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this aggregate. |
    | ``reserved`` | ``tuple`` of ``str`` | ``()`` | Names of removed fields that no field may use again. Registration raises ``IncorrectUsageError`` when a declared field uses one. On an event-sourced aggregate, ``protean ir diff`` rates the removal of a reserved field as safe. Replay drops an assignment to a reserved name, a call to its ``add_<name>`` or ``remove_<name>`` helper, and a list call that changes it, such as ``append`` or ``remove``, with the child entities those calls would add. |

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values.

    Raises:
        TypeError: A positional argument is passed.
    """

    element_type: ClassVar[str] = DomainObjects.AGGREGATE

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            auto_add_id_field: bool = True,
            fact_events: bool = False,
            indexes: "tuple[Index, ...]" = (),
            database: str = "default",
            stream_category: str | None = None,
            limit: int | None = 100,
            suppress_checks: tuple[str, ...] = (),
            reserved: tuple[str, ...] = (),
            event_sourced: bool = False,
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._init_aggregate_subclass()

    @classmethod
    def _init_aggregate_subclass(cls) -> None:
        # Each subclass gets its own event-sourcing maps. It would otherwise
        # share the base class's dicts.
        cls._projections = defaultdict(set)
        cls._events_cls_map = {}

    # The underscore keys a stored aggregate holds, which rebuild mode takes back.
    _rebuild_keys: ClassVar[Mapping[str, type]] = {"_version": int}

    _version: int = PrivateAttr(default=-1)
    _next_version: int = PrivateAttr(default=0)
    _event_position: int = PrivateAttr(default=-1)

    # The identity from before the first event, held here while the first event's
    # handler runs with the identifier unset.
    _held_identity: Any = PrivateAttr(default=None)

    # ``repo.get(id, at_version=...)`` and ``repo.get(id, as_of=...)`` set this
    # marker. A temporal aggregate is read-only. ``raise_()`` refuses new
    # events on it.
    _is_temporal: bool = PrivateAttr(default=False)

    # The factory fills these event-sourcing maps.
    _projections: ClassVar[defaultdict[str, set[Any]]] = defaultdict(set)
    _events_cls_map: ClassVar[dict[str, Any]] = {}

    if TYPE_CHECKING:
        # Declared for static checkers only. The fact event factory sets it on
        # each aggregate that opts into fact events.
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
    _moved_options: ClassVar[Mapping[str, str]] = SCHEMA_NAME_MOVED

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        """Add ``_version`` to ``__container_fields__``, so the repository persists and reloads it.

        Optimistic concurrency needs the version.
        """
        super().__pydantic_init_subclass__(**kwargs)

        fields_dict = getattr(cls, _FIELDS, {})
        fields_dict["_version"] = ResolvedField("_version", None, int)
        setattr(cls, _FIELDS, fields_dict)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        # ``_version`` is a private attribute, and ``extra="forbid"`` would
        # reject it. This method removes it from the kwargs before Pydantic
        # init.
        version = kwargs.pop("_version", None)
        if version is None:
            version = -1

        with _undo_joins_on_failure(self):
            super().__init__(**kwargs)

        self._version = version

        self._set_root_and_owner(self, self)

        self._next_version = self._version + 1

    @override
    def __copy__(self) -> typing.Self:
        """Return a shallow copy that is its own root and has its own state and events.

        The copy holds the same child entities, which keep their root and owner.
        """
        copied = super().__copy__()
        # ``_set_root_and_owner`` would also make the copy the root of the
        # shared children.
        copied._root = copied
        copied._owner = copied
        copied._events = list(self._events)
        return copied

    @override
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> typing.Self:
        copied = super().model_copy(update=update, deep=deep)
        if deep and update:
            # Pydantic calls ``__copy__`` and then deep-copies what the copy
            # holds. The copy's references to itself then name another object.
            copied._root = copied
            copied._owner = copied
            _bind_association_methods(copied)
        return copied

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
        its own error while it runs on this aggregate, its field changes stay,
        except a change of the identifier by the first event's handler.

        The first event on an event-sourced aggregate must set the identifier,
        whatever its default. It must also set every other field that refuses
        ``None`` and has no constant default and no ``list``, ``set`` or ``dict``
        factory. A time field takes the event's time. The state the event gives a blank aggregate must also
        pass every field check and every ``post`` invariant, as on a load. A
        second ``raise_()`` call after the first one returns cannot repair that
        state. A fact event is not checked.

        The first event's handler runs once when each value of the aggregate has
        the type of a blank aggregate's value and equals (``==``) it, the
        aggregate holds no child entity, and the constructor received no
        identifier. An identifier that Protean generated or that
        ``_create_new()`` set does not count as a difference. In every other case
        the handler runs twice, first on a blank aggregate. An error in that
        first run leaves this aggregate's fields unchanged. The identifier, even
        one with a constant default, reads as ``None`` in the handler until the
        handler assigns it. A load starts it with ``None`` too.

        Raises:
            ConfigurationError: The event belongs to another aggregate.
            IncorrectUsageError: The aggregate was loaded at a version or a
                time, or the event has no ``@apply`` handler.
            InvalidOperationError: The handler assigns an identifier other than
                the one the aggregate holds.
            ValidationError: The first event leaves such a field unset or gives
                a state that a load refuses, or an invariant or a field check
                fails.
        """
        if self._is_temporal:
            raise IncorrectUsageError(
                "Cannot raise events on a temporally-loaded aggregate. "
                "Temporal aggregates are read-only."
            )

        if event.meta_.part_of != self.__class__:
            raise ConfigurationError(
                f"Event `{event.__class__.__name__}` is not associated with"
                f" aggregate `{self.__class__.__name__}`"
            )

        self._warn_if_deprecated(event.__class__)

        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        identifier = getattr(self, id_field_name) if id_field_name else None
        if identifier is None:
            # The creation handler can raise this event before it assigns the
            # identifier.
            identifier = self._held_identity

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

    def _event_mark(self) -> _EventMark:
        """Record the event bookkeeping so ``_rewind_events`` can go back to it."""
        return list(self._events), self._version, self._event_position

    def _rewind_events(self, mark: _EventMark) -> None:
        """Drop events raised since ``mark`` and restore the counters they moved."""
        events, version, self._event_position = mark
        # Only an event-sourced aggregate moves its version when it raises an event.
        # On any other, a rollback since the mark can have set the version back.
        if self.meta_.is_event_sourced:
            self._version = version
        # A rollback since the mark can have removed a fact event, so the count of
        # events does not show which ones are new.
        known = {id(event) for event in events}
        self._events[:] = [event for event in self._events if id(event) in known]

    def _record_event(self, event: Any, stream: str) -> None:
        """Enrich ``event`` with metadata and append it to ``_events``.

        On an event-sourced aggregate, also run the event's ``@apply``
        handler inside ``atomic_change``. ``raise_()`` undoes the counters
        and ``_events`` if this raises.
        """
        applies = (
            self.meta_.is_event_sourced and not event.__class__.meta_.is_fact_event
        )
        # A handler can raise another event during replay, while the version is
        # still -1. That event is not the first of the stream.
        is_first = (
            applies
            and self._version == -1
            and self._event_position == -1
            and not self._replaying
        )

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

        event_with_metadata = event.__class__._rebuild_from_values(
            **event._live_values(),
            _expected_version=self._event_position,
            _metadata=metadata,
        )

        change = _first_event_change(self) if is_first else atomic_change(self)
        if is_first:
            blank = type(self)._create_for_reconstitution()
            if not holds_starting_state(self, blank):
                blank._held_identity = _identity_of(self)
                blank._apply(event_with_metadata)
                _refuse_unset_fields(blank, _UNSET_BY_FIRST_EVENT)
                _run_rebuild_checks(blank)

        # A fact event goes to its own stream and is appended without a
        # version check, so it does not move this stream's position.
        if not event.__class__.meta_.is_fact_event:
            self._event_position = self._event_position + 1
        self._events.append(event_with_metadata)

        # On an event-sourced aggregate, the ``@apply`` handler changes state in
        # place. ``@apply`` is then the one place that changes state, on the
        # live path and in event replay. ``atomic_change`` checks the
        # invariants before and after the handler. This keeps the aggregate
        # valid.
        if applies:
            with change:
                self._apply_handler(event_with_metadata)

    @staticmethod
    def _warn_if_deprecated(event_cls: type[BaseEvent]) -> None:
        """Warn once per event type per domain when a deprecated event is raised.

        The domain records the warned types. Each run builds a new domain.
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
        """Run the ``@apply`` handlers for ``event`` without changing ``_version``.

        ``raise_()`` calls it on the live path. ``_apply()`` would increment
        ``_version`` a second time there. Every event an event-sourced
        aggregate raises needs an ``@apply`` handler, and a missing one raises
        ``IncorrectUsageError``.

        ``applying_aggregate`` holds this aggregate while the handlers run, and
        gets its previous value back when they return or raise.

        Before the handlers run, each ``on="save"`` field takes the event's
        ``headers.time``, and each ``on="create"`` field that holds no value
        takes it too. An event whose ``headers.time`` is ``None`` sets no
        time. A handler may assign either field from the event, and its value
        stays.
        """
        event_name = fqn(event.__class__)

        if event_name not in self._projections:
            raise IncorrectUsageError(
                f"No @apply handler registered for event `{event_name}` "
                f"in `{self.__class__.__name__}`"
            )

        time = event._metadata.headers.time
        if time is not None:
            # A direct ``__dict__`` write skips the write checks. The ``atomic_change``
            # block around a live write restores ``__dict__`` when a check fails.
            for name in time_role_fields(type(self), "save"):
                self.__dict__[name] = time
            for name in time_role_fields(type(self), "create"):
                if self.__dict__.get(name) is None:
                    self.__dict__[name] = time

        with applying(self, time):
            for fn in self._projections[event_name]:
                fn(self, event)

    def _apply(self, event: Any) -> None:
        """Apply ``event`` during replay and increment ``_version`` by one.

        ``_replaying`` is set while the ``@apply`` handler runs. An assignment
        to a reserved name is then dropped instead of raising. So is a call to
        the ``add_<name>`` or ``remove_<name>`` helper of a reserved
        association, along with any child entities it would have added. So are
        ``append``, ``extend``, ``+=``, ``remove``, ``pop``, ``clear`` and
        ``del`` on a reserved name. A handler that reads, compares or reorders
        the list raises, and so do ``get_one_from_<name>`` and
        ``filter_<name>``. The live ``raise_`` path does not set the flag, so a
        live write, list call or helper call on a reserved name still raises.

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
            # check for a leading underscore comes first to keep that path
            # cheap.
            #
            # During replay only, the ``add_<name>`` and ``remove_<name>``
            # helpers of a reserved (removed) association become no-ops, much
            # as ``__setattr__`` drops an assignment to a reserved name. Child
            # entities those calls would have added are dropped with them.
            # ``get_one_from_``/``filter_`` still raise: a handler that reads a
            # removed collection depends on it. A method the class itself
            # defines under such a name is found by normal lookup and still
            # runs. The reserved name itself returns a stand-in that drops the
            # calls that add or remove a child and refuses to be read.
            #
            # The replay flag is read straight from the private-attribute dict,
            # not through ``getattr``, so a half-built instance (no
            # ``__pydantic_private__`` yet) cannot recurse back in here.
            if not name.startswith("_"):
                try:
                    private = object.__getattribute__(self, "__pydantic_private__")
                except AttributeError:
                    private = None
                if private and private.get("_replaying", False):
                    reserved = type(self).meta_.reserved
                    prefix, _, rest = name.partition("_")
                    if prefix in ("add", "remove") and rest in reserved:
                        return _dropped_helper
                    if name in reserved:
                        return _DroppedChildList(type(self), name)
            return super().__getattr__(name)

    @classmethod
    def _create_for_reconstitution(cls) -> typing.Self:
        """Create a blank aggregate for event replay, without running its constructor.

        A field with a constant default holds that value, and a field with a
        ``list``, ``set`` or ``dict`` factory holds a new empty collection. The
        identifier, whatever its default, and every other field hold ``None``.
        No other factory runs, because it could give a different value on each
        load.

        The method calls ``__new__`` and skips ``__init__``, so the
        required-field checks do not run. Pydantic converts each constant
        default it uses to its field's type, and a default that fails its field's checks
        stays unconverted. The method sets up the internal state that lets
        ``@apply`` handlers change fields through ``__setattr__``. The Pydantic
        internals are set up the same way as in ``BaseEntity.__deepcopy__``, so
        a change to one needs the same change in the other.
        """
        check_held(cls)
        aggregate = cls.__new__(cls)

        object.__setattr__(aggregate, "__dict__", {})
        object.__setattr__(aggregate, "__pydantic_extra__", None)
        object.__setattr__(aggregate, "__pydantic_fields_set__", set())

        private: dict[str, Any] = {
            "_version": -1,
            "_next_version": 0,
            "_event_position": -1,
            "_held_identity": None,
            "_is_temporal": False,
            "_initialized": False,
            "_state": _EntityState(),
            "_root": None,
            "_owner": None,
            "_has_joined": False,
            "_children_marked": [],
            "_temp_cache": AssociationCache(),
            "_events": [],
            "_disable_invariant_checks": True,  # Replay runs without checks.
            "_atomic_snapshots": [],
            "_open_writes": [],
            "_replaying": False,  # ``_apply`` sets it for each event.
            "_invariants": defaultdict(dict),
        }
        object.__setattr__(aggregate, "__pydantic_private__", private)

        aggregate._root = aggregate
        aggregate._owner = aggregate

        aggregate.__dict__.update(starting_values(cls))

        _init_reference_shadows(aggregate)
        _bind_association_methods(aggregate)
        bind_fields(aggregate)

        aggregate._discover_invariants()

        aggregate._initialized = True
        return aggregate

    @classmethod
    def _create_new(cls, **identity_kwargs: Any) -> typing.Self:
        """Create a new event-sourced aggregate that holds its identity and its starting values.

        A field with a constant default holds that value, and a field with a
        ``list``, ``set`` or ``dict`` factory holds an empty collection. Every
        other field holds ``None``.

        Factory methods call it. The creation event's ``@apply`` handler sets
        the rest of the state through ``raise_()``, so the constructor does
        not need every required field. ``raise_()`` refuses a creation event
        that leaves such a field, or the identifier, unset, or that gives a
        state a load would refuse::

            order = Order._create_new()
            order.raise_(OrderCreated(order_id=str(order.id), ...))

        Raises:
            IncorrectUsageError: A Pydantic ``@field_validator`` or
                ``@validator`` names the identifier or ``"*"``, or the class
                has a ``model_config`` that differs from the one Protean sets.
                This method runs neither on the identity. It does not raise
                for a ``@root_validator``, and it does not run one.
            ValidationError: The identity fails the identifier field's
                validation, or it runs past 36 characters on an identifier
                that Protean sizes to 36.
        """
        # An unregistered class gets the registration error first.
        check_held(cls)
        id_field_name = getattr(cls, _ID_FIELD_NAME)
        _refuse_pydantic_hooks_on_identity(cls, id_field_name)

        aggregate = cls._create_for_reconstitution()
        aggregate._disable_invariant_checks = False  # A new aggregate runs its checks.

        aggregate.__dict__[id_field_name] = cls._new_identity(  # pyright: ignore[reportIndexIssue]
            id_field_name, identity_kwargs
        )
        overflow = generated_identity_overflow(cls, aggregate.__dict__)
        if overflow is not None:
            raise overflow[1]

        return aggregate

    @classmethod
    def _new_identity(cls, id_field_name: str, identity_kwargs: dict[str, Any]) -> Any:
        """Return the identity ``_create_new`` sets, converted as the constructor converts it.

        A given value, or one from the field's default factory, goes through the
        identifier field's validation. A ``field(identifier=True)`` identifier
        with no default factory takes its value from the caller only. Any other
        identifier with no default factory, such as ``String(identifier=True)``,
        gets a generated identity in the form the field holds, validated the
        same way.

        Raises:
            ValidationError: The value fails the identifier field's validation,
                or a ``field(identifier=True)`` identifier with no default
                factory gets no value. The error carries the field's own
                ``error_messages`` text.
        """
        field_info = cls.model_fields[id_field_name]
        values: dict[str, Any]
        if id_field_name in identity_kwargs:
            values = {id_field_name: identity_kwargs[id_field_name]}
        elif field_info.default_factory is not None:
            values = {
                id_field_name: field_info.get_default(
                    call_default_factory=True, validated_data={}
                )
            }
        elif _takes_identity_from_caller(cls, id_field_name):
            # Validation of no value raises the field's "required" error.
            values = {}
        else:
            # A field with no default factory, such as ``String(identifier=True)``,
            # gets the generated identity in the form the field holds.
            generated = _generate_identity()
            if isinstance(generated, UUID):
                generated = str(generated)
            id_field_obj = getattr(cls, _FIELDS, {}).get(id_field_name)
            values = {id_field_name: identity_value(id_field_obj, generated)}

        try:
            validated = _identity_validator(cls, id_field_name).model_validate(values)
        except PydanticValidationError as exc:
            errors, codes = pydantic_errors_and_codes(exc, cls)
            raise ValidationError(errors, codes=codes) from exc
        return getattr(validated, id_field_name)

    @classmethod
    def from_events(cls, events: list[Any]) -> typing.Self:
        """Rebuild an event-sourced aggregate from its events.

        The aggregate starts with each constant default and an empty collection
        for each ``list``, ``set`` or ``dict`` factory. Every other field
        starts with ``None``. So does the identifier, whatever its default. A
        ``timestamp()`` field takes its value from the time of an event. After
        the last event, no field that refuses ``None`` may hold ``None``.

        Invariants are off while the events apply. After the last event, every
        field check and every ``post`` invariant of the aggregate and its child
        entities runs once. No ``pre`` invariant runs.

        Raises:
            IncorrectUsageError: ``events`` is empty.
            ValidationError: A field that refuses ``None`` holds ``None`` after
                the last event, the final state fails a field check or a
                ``post`` invariant, or an ``@apply`` handler assigns a value
                the field refuses.
        """
        if not events:
            raise IncorrectUsageError(
                f"Cannot reconstitute `{cls.__name__}` from an empty event list"
            )

        aggregate = cls._replay(events)
        aggregate._check_replayed_state()
        aggregate._disable_invariant_checks = False
        return aggregate

    @classmethod
    def _replay(cls, events: list[Any]) -> typing.Self:
        """Apply ``events`` to a blank aggregate and return it unchecked, with invariant checks off."""
        aggregate = cls._create_for_reconstitution()
        for event in events:
            aggregate._apply(event)
        return aggregate

    def _check_replayed_state(self) -> None:
        """Run every field check and ``post`` invariant on the state a replay ended with.

        The checks are the ones rebuild mode runs on a stored aggregate. They run
        on a copy, so the aggregate itself stays as the events left it.

        Raises:
            ValidationError: A field that refuses ``None`` holds ``None``, or
                the state fails a field check or a ``post`` invariant.
        """
        _refuse_unset_fields(self, _UNSET_AFTER_REPLAY)
        _run_rebuild_checks(self)


_UNSET_AFTER_REPLAY = (
    "holds `None` after the last event, and the field does not accept `None`. "
    "The creation event must carry it, and its `@apply` method must set it"
)
_UNSET_BY_FIRST_EVENT = (
    "holds `None` after the first event, and the field does not accept `None`. "
    "The creation event must carry it, and its `@apply` method must set it"
)


def _refuse_unset_fields(
    aggregate: BaseAggregate, message: str, also_unset: str | None = None
) -> None:
    """Raise one ``ValidationError`` for all fields that refuse ``None`` and hold ``None``.

    ``also_unset`` names a field that counts as unset whatever it holds.
    """
    names = fields_left_none(aggregate)
    if also_unset is not None and also_unset not in names:
        names.append(also_unset)
    if names:
        raise ValidationError({name: [message] for name in names})


def _run_rebuild_checks(aggregate: BaseAggregate) -> None:
    """Build a copy of ``aggregate`` in rebuild mode, which raises when a load of its state would."""
    # A class can define its own ``from_dict(cls, data)``.
    build_from_dict(type(aggregate), checked_values(aggregate), rebuild=True)


def element_to_fact_event(element_cls: type[Any]) -> Any:
    """Build the fact event class of an aggregate, or a value object field for an entity.

    A fact event stores the state of an aggregate at a point in time. Domain
    initialization calls this function for each aggregate registered for
    fact events. A ``HasOne`` association becomes a value object built from
    its target class, and a ``HasMany`` association becomes a list of them.
    """
    return _pydantic_element_to_fact_event(element_cls)


def _pydantic_element_to_fact_event(element_cls: type[Any]) -> Any:
    """Return a ``ValueObject`` field for an entity, or a new fact event class for an aggregate.

    For an aggregate, the function also stores the class on
    ``_fact_event_cls``. The return type is ``Any`` because both branches go
    through the untyped ``ValueObject`` field factory or a dynamic ``type()``
    call.
    """
    if element_cls.element_type == DomainObjects.ENTITY:
        vo_cls = value_object_from_entity(element_cls)
        return ValueObject(value_object_cls=vo_cls)

    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {}
    association_descriptors: dict[str, ValueObject | ValueObjectList] = {}
    model_field_info = getattr(element_cls, "model_fields", {})
    time_roles = set(time_role_fields(element_cls))
    projection = _Projection()

    for key, value in fields(element_cls).items():
        # Pydantic treats a ``_`` prefix as private, so internal fields such as
        # ``_version`` stay out.
        if isinstance(value, Reference) or key.startswith("_"):
            continue

        if isinstance(value, (HasOne, HasMany)):
            association_descriptors[key] = _fact_event_association(
                key, value, annotations, namespace
            )

        elif isinstance(value, ValueObject):
            # ``value_object_cls`` is typed ``type[BaseValueObject] | str``,
            # because it holds a string reference during registration. Fact
            # events are built after resolution, so it holds the class.
            assert not isinstance(value.value_object_cls, str)
            descriptor = projection.descriptor(value)
            held_cls = cast(Any, descriptor.value_object_cls)
            annotations[key] = Annotated[held_cls | None, _DescriptorRefusesDict()]
            namespace[key] = None
            association_descriptors[key] = descriptor

        elif isinstance(value, ResolvedField):
            # A built-in field has a native schema, so the fact event field
            # leaves off its metadata (length bounds, sanitize).
            finfo = _projected_info(value, model_field_info.get(key))
            if finfo:
                _project_resolved_field(
                    element_cls,
                    key,
                    value,
                    finfo,
                    annotations,
                    namespace,
                    projection,
                    key in time_roles,
                )

    ns = {"__annotations__": annotations, **namespace, FRAMEWORK_BUILT: True}
    event_cls = type(
        f"{element_cls.__name__}FactEvent",
        (BaseEvent,),
        ns,
    )
    setattr(event_cls, COPIED_FROM, element_cls)

    cf = getattr(event_cls, _FIELDS, {})
    cf.update(association_descriptors)
    setattr(event_cls, _FIELDS, cf)

    element_cls._fact_event_cls = event_cls

    return event_cls


def _fact_event_association(
    key: str,
    value: HasOne | HasMany,
    annotations: dict[str, Any],
    namespace: dict[str, Any],
) -> ValueObject | ValueObjectList:
    """Add a fact event field for a ``HasOne`` or ``HasMany`` association.

    The function turns the associated entity into a value object. It adds the
    field's annotation and default to ``annotations`` and ``namespace``. It
    returns the descriptor that the fact event records for the field.
    """
    # ``to_cls`` is typed ``str | type``, because an association holds a string
    # reference during registration. Fact events are built at domain init,
    # after resolution, so it holds the target class.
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
        annotations[key] = Annotated[vo_cls | None, _DescriptorRefusesDict()]
        namespace[key] = None
        return vo_descriptor

    list_descriptor = ValueObjectList(content_type=vo_descriptor)
    # ``vo_cls`` is derived at run time, and mypy cannot treat a variable as a
    # type in this generic alias.
    annotations[key] = list[vo_cls]  # type: ignore[valid-type]
    namespace[key] = PydanticField(default_factory=list)
    return list_descriptor


def aggregate_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build an aggregate class from ``element_cls`` and the decorator options.

    Domain registration calls it. The returned class records its
    ``@invariant`` and ``@apply`` methods, and its stream category gets the
    ``<domain name>::`` prefix.

    Raises:
        IncorrectUsageError: A concrete aggregate declares a unique or
            identifier ``str`` field with no ``max_length``. An ``auto()``
            identifier on the ``uuid`` identity strategy needs none.
    """
    _normalize_aggregate_opts(opts)

    base_cls = BaseAggregate

    element_cls = _derive_element_class(element_cls, base_cls, **opts)
    reject_raw_indexes(element_cls)

    # The derived class is always a ``BaseAggregate`` subclass at run time.
    # The cast makes the injected class attributes (``_invariants``,
    # ``meta_``, ``_projections``, ``_events_cls_map``) visible to both type
    # checkers.
    aggregate_cls = cast("type[BaseAggregate]", element_cls)

    _normalize_reserved_names(aggregate_cls)

    if aggregate_cls.meta_.is_event_sourced:
        refuse_unique_fields_under_event_sourcing(aggregate_cls, aggregate_cls)
    if not aggregate_cls.meta_.abstract:
        refuse_unbounded_key_strings(aggregate_cls, domain)

    _register_invariants(aggregate_cls, aggregate_cls._invariants)

    aggregate_cls.meta_.stream_category = (
        f"{domain.normalized_name}::{aggregate_cls.meta_.stream_category}"
    )

    _register_apply_handlers(aggregate_cls)

    if not aggregate_cls.meta_.abstract:
        _bind_reference_shadows(aggregate_cls)

    return element_cls


def refuse_unique_fields_under_event_sourcing(
    element_cls: type, aggregate_cls: type
) -> None:
    """Reject a ``unique=True`` field, other than the identifier, on ``element_cls``.

    ``aggregate_cls`` is the event-sourced aggregate whose cluster holds
    ``element_cls``. Pass the aggregate as both arguments to check the
    aggregate's own fields.

    Raises:
        IncorrectUsageError: When a field that is not the identifier declares
            ``unique=True``.
    """
    for field_name, field_obj in declared_fields(element_cls).items():
        # An identifier is always unique, and the stream name keeps it
        # unique, so it is exempt.
        if not getattr(field_obj, "unique", False) or getattr(
            field_obj, "identifier", False
        ):
            continue

        if element_cls is aggregate_cls:
            owner = f"`{aggregate_cls.__name__}` is event-sourced"
        else:
            owner = (
                f"`{element_cls.__name__}` belongs to the event-sourced "
                f"aggregate `{aggregate_cls.__name__}`"
            )
        raise IncorrectUsageError(
            f"`{element_cls.__name__}.{field_name}` declares `unique=True`, but "
            f"{owner}. The event store keeps one stream per aggregate and cannot "
            f"check a value across aggregates, so remove `unique=True`."
        )


def _normalize_aggregate_opts(opts: dict[str, Any]) -> None:
    """Normalize the ``limit`` and ``event_sourced`` options in place.

    Raises:
        ConfigurationError: When ``opts`` names ``is_event_sourced``.
    """
    if "limit" in opts and opts["limit"] is not None and opts["limit"] < 0:
        opts["limit"] = None

    # The internal storage key is ``is_event_sourced``, so
    # ``_check_element_options`` would accept it as a known option. The check
    # runs here, before ``event_sourced`` moves into that key. The
    # ``@domain.aggregate`` decorator and ``domain.register`` both route
    # through this factory.
    if "is_event_sourced" in opts:
        raise ConfigurationError(
            "Renamed option(s): `is_event_sourced` is now `event_sourced`"
        )
    if "event_sourced" in opts:
        # The option is documented as a ``bool``. A value like ``None`` would
        # otherwise reach ``meta_`` and the IR wire node, and suppress the
        # default.
        opts["is_event_sourced"] = bool(opts.pop("event_sourced"))


def _normalize_reserved_names(aggregate_cls: type["BaseAggregate"]) -> None:
    """Store the aggregate's ``reserved`` option as a tuple of field names.

    Raises:
        IncorrectUsageError: When a reserved name is not a string, cannot be a
            field name, or is declared as a live field.
    """
    # Replay drops assignments to reserved names, list calls that change them
    # and calls to their ``add_`` and ``remove_`` helpers (see ``_apply``,
    # ``BaseEntity.__setattr__`` and ``BaseAggregate.__getattr__``).
    reserved = aggregate_cls.meta_.reserved
    if isinstance(reserved, str):
        reserved = (reserved,)
    else:
        try:
            reserved = tuple(reserved)
        except TypeError:
            # A scalar such as ``reserved=123`` or ``reserved=None`` is not
            # iterable. Wrapped, it fails the string check below like a
            # non-string element, and no raw ``TypeError`` escapes.
            reserved = (reserved,)
    if not all(isinstance(name, str) for name in reserved):
        raise IncorrectUsageError(
            f"`reserved` on aggregate `{aggregate_cls.__name__}` must be field "
            f"names (strings)"
        )

    # A reserved name stands for a field that once existed, so it has to look
    # like a field name. An empty or private name never can. Reserving a
    # private name would make ``__setattr__`` drop writes to Protean's own
    # internals. For example, reserving ``_replaying`` would drop the
    # ``finally`` reset in ``_apply``, and the aggregate would stay in replay
    # mode.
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

    # Only ``declared_fields`` holds the value object and association fields
    # (``HasMany``, ``HasOne``, ``Reference``). A scan of ``model_fields``
    # would miss them. A live value object or association could then share a
    # reserved name and be dropped on every replay.
    collisions = [name for name in declared_fields(aggregate_cls) if name in reserved]
    if collisions:
        raise IncorrectUsageError(
            f"Field(s) {sorted(collisions)} on aggregate "
            f"`{aggregate_cls.__name__}` reuse a reserved name; a reserved name "
            f"can never be declared again as a field"
        )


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
    """Context manager that turns off invariant checks on an aggregate inside the block.

    On exit, the block checks each status field of the aggregate and of its
    child entities, from the field's value at entry to its value at exit.
    Batched changes, and the ``@apply`` handlers of an event-sourced
    aggregate, then count as one transition.

    When the checks on exit fail, the aggregate, its child entities, and the
    children linked inside the block go back to their state from block entry.
    Events raised inside the block are discarded, and ``_version`` and
    ``_event_position`` go back to their values from block entry.
    An exception raised by the block body does not undo the block's changes.

    A save of the aggregate, or of one of its entities, inside the block
    raises ``IncorrectUsageError``. So does a ``UnitOfWork`` commit after
    ``repository.add()`` saved the aggregate. Save and commit after the block
    exits. When the error leaves the block and the exit check also fails, the
    block undoes its changes and raises the ``IncorrectUsageError``.
    ``DAO.delete()``, ``DAO.update_all()`` and ``DAO.delete_all()`` run
    no such check, so a row deleted inside the block stays deleted when the
    exit check fails.

    Args:
        aggregate: The aggregate whose invariant checks the block turns off.
    """

    #: Whether entering the block runs the aggregate's ``@invariant.pre`` checks.
    _run_precheck: ClassVar[bool] = True

    def __init__(self, aggregate: Any) -> None:
        self.aggregate = aggregate
        self._entity_snapshots: list[_EntitySnapshot] = []
        self._event_mark: _EventMark = ([], 0, 0)
        self._checks_were_disabled = False
        self._stamps: tuple[_ApplyRun, dict[int, Any]] | None = None

    def __enter__(self) -> None:
        if self._run_precheck:
            self.aggregate._precheck()
        self._entity_snapshots = self._take_snapshots()
        self._stamps = _stamp_mark()
        # A plain, value object or ``Reference`` assignment in the block takes no
        # snapshot. When a ``pre`` invariant opens the block, the write that runs
        # the invariant needs these to undo it.
        _add_to_open_writes(self.aggregate, self._entity_snapshots)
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
        # The exit checks below need invariant checks on.
        self.aggregate._disable_invariant_checks = False
        self.aggregate._atomic_snapshots.pop()

        # Only a failed check on exit undoes the block. An exception raised by
        # the block body leaves its changes in place.
        try:
            if exc_type is None:
                self._validate_status_transitions()

            self.aggregate._postcheck()
        except BaseException:
            self._undo_changes()
            # A caller catches the save rejection around the block, so the
            # failed exit check must not replace it.
            if isinstance(exc_val, _SaveInsideAtomicChangeError):
                return
            raise
        finally:
            self.aggregate._disable_invariant_checks = self._checks_were_disabled

    def _undo_changes(self) -> None:
        """Put the aggregate and its children back to their state from block entry."""
        _restore_entities(self._entity_snapshots)
        _rewind_stamps(self._stamps)
        # Events raised inside the block describe the undone changes, so they
        # go too.
        self.aggregate._rewind_events(self._event_mark)

    def _validate_status_transitions(self) -> None:
        """Raise ``ValidationError`` when a status field's change from block entry to exit is not allowed.

        The check covers the status fields of the aggregate and of every child
        entity the block snapshotted, including children linked or removed
        inside the block. The aggregate is checked first.
        """
        for snapshot in self._entity_snapshots:
            entity = snapshot.entity
            for fname, fobj in getattr(entity.__class__, _FIELDS, {}).items():
                if isinstance(fobj, ResolvedField) and fobj.transitions is not None:
                    _check_status_transition(
                        fname,
                        snapshot.values.get(fname),
                        getattr(entity, fname, None),
                        fobj.transitions,
                        field_text(entity.__class__, fname, "transitions"),
                    )


def _check_status_transition(
    fname: str,
    start_value: Any,
    end_value: Any,
    transitions: dict[Any, list[Any]],
    text: str | None = None,
) -> None:
    """Raise ``ValidationError`` when ``transitions`` forbids the move from start to end.

    An unchanged value, or a start of ``None``, passes. ``text`` replaces each
    default message.
    """
    if start_value is None:
        return

    start = start_value.value if isinstance(start_value, Enum) else start_value
    end = end_value.value if isinstance(end_value, Enum) else end_value

    if start == end:
        return

    if start not in transitions:
        raise ValidationError(
            {
                fname: [
                    text
                    if text is not None
                    else (
                        f"Invalid status transition from '{start}'. "
                        f"'{start}' is a terminal state with no "
                        "allowed transitions"
                    )
                ]
            }
        )

    allowed = transitions[start]
    if end not in allowed:
        allowed_str = ", ".join(str(state) for state in allowed)
        raise ValidationError(
            {
                fname: [
                    text
                    if text is not None
                    else (
                        f"Invalid status transition from '{start}' "
                        f"to '{end}'. "
                        f"Allowed transitions: {allowed_str}"
                    )
                ]
            }
        )


class _SaveInsideAtomicChangeError(IncorrectUsageError):
    """A save, or a ``UnitOfWork`` commit, of an aggregate inside an open ``atomic_change`` block or write."""


def _reject_save_inside_atomic_change(entity_obj: Any) -> None:
    """Raise ``IncorrectUsageError`` when ``entity_obj``'s aggregate is inside an open ``atomic_change`` block or write.

    A write is open while its ``pre`` invariants run. A ``HasOne`` assignment, an
    ``add_<name>`` call and a ``remove_<name>`` call are open until they return.

    A projection, or an entity saved on its own, has no aggregate, so it passes.
    """
    root = getattr(entity_obj, "_root", None) or entity_obj
    if not isinstance(root, BaseAggregate):
        return
    if root._open_writes:
        raise _SaveInsideAtomicChangeError(
            f"`{type(root).__name__}` cannot be saved inside an invariant that a "
            "change to it runs. Save it after the change."
        )
    if root._atomic_snapshots:
        raise _SaveInsideAtomicChangeError(
            f"`{type(root).__name__}` cannot be saved inside an open "
            "`atomic_change` block. Save it after the block exits."
        )


class _pre_persist_change(atomic_change):
    """An ``atomic_change`` block for one pre-persist hook of ``DAO.save``.

    An ``auto_now`` stamp or an enricher's audit field is not a business
    change. The ``@invariant.pre`` checks guard a business change against the
    current state, so they do not run on entry. The exit checks run as in
    ``atomic_change``. When they fail, or when the hook itself raises, the
    hook's writes are undone.

    The aggregate was valid before the hook ran, so a ``ValidationError`` gets
    a ``location`` that names the hook. The hook's own ``ValidationError``
    keeps any ``location`` it already has.

    When the hook raises, the exit checks are skipped. A check on the hook's
    half-finished writes could otherwise hide the hook's own exception.

    Args:
        aggregate: The aggregate that the hook writes to.
        location: The name of the hook, used as the error ``location``.
        writes_only: The one entity the hook writes to. The ``auto_now``
            stamp and the ``timestamp(on="save")`` refresh write fields of one
            entity. The block then snapshots only the
            aggregate and that entity. Without ``writes_only``, the block
            snapshots the whole tree, because an enricher can change any
            child.
    """

    _run_precheck = False

    def __init__(
        self,
        aggregate: "BaseAggregate",
        location: str,
        *,
        writes_only: BaseEntity | None = None,
    ) -> None:
        super().__init__(aggregate)
        self._location = location
        self._writes_only = writes_only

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
            self._undo_changes()
            # A location the hook set on its own error is more specific.
            if isinstance(exc_val, ValidationError) and exc_val.location is None:
                exc_val.location = self._location
            return
        try:
            super().__exit__(None, None, None)
        except ValidationError as exc:
            exc.location = self._location
            raise


class _first_event_change(atomic_change):
    """An ``atomic_change`` block for the first event on an aggregate.

    The identifier, even one with a constant default, holds ``None`` until the
    handler assigns it, because a load starts it with ``None``. On exit, a field
    that refuses ``None`` and holds ``None`` raises before any ``post`` invariant
    can fail on it. The checks a load runs come next, on a copy. A failed check
    undoes the block's changes.
    """

    @override
    def __enter__(self) -> None:
        super().__enter__()
        # The block's snapshots hold the identity, so an undo restores it.
        self.aggregate._held_identity = _identity_of(self.aggregate)
        if self._id_field_name is not None:
            self.aggregate.__dict__[self._id_field_name] = None

    @property
    def _id_field_name(self) -> str | None:
        """The name of the identifier, or ``None`` when the class declares none."""
        name: str | None = getattr(type(self.aggregate), _ID_FIELD_NAME, None)
        return name

    @override
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        held = self.aggregate._held_identity
        self.aggregate._held_identity = None
        if exc_type is None:
            try:
                self._check_first_state(held)
            except BaseException:
                self.aggregate._atomic_snapshots.pop()
                self.aggregate._disable_invariant_checks = self._checks_were_disabled
                self._undo_changes()
                raise
        elif self._id_field_name is not None:
            # The handler may have assigned another identifier before it raised.
            self.aggregate.__dict__[self._id_field_name] = held
        super().__exit__(exc_type, exc_val, exc_tb)

    def _check_first_state(self, held: Any) -> None:
        """Raise when a load would refuse the state, or the identity differs from ``held``."""
        identity = _identity_of(self.aggregate)
        _refuse_unset_fields(
            self.aggregate,
            _UNSET_BY_FIRST_EVENT,
            also_unset=self._id_field_name if identity is None else None,
        )
        if identity != held:
            raise InvalidOperationError("Identifiers cannot be changed once set")
        _run_rebuild_checks(self.aggregate)


def apply[F: typing.Callable[..., None]](fn: F) -> F:
    """Mark a method that applies one event type to an event-sourced aggregate.

    The method changes the aggregate's state for its event. It must take a
    single argument annotated with the event class::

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

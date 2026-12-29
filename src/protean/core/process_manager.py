"""The process manager base class and the factory that registers a process manager."""

import contextlib
import logging
from collections.abc import Callable
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Optional,
    Self,
    Union,
    cast,
    override,
)

from pydantic import BaseModel, ConfigDict, PrivateAttr, ValidationError
from pydantic_core import PydanticUndefined, to_jsonable_python

from protean.core.entity import check_status_assignment, refuse_frozen_assignment
from protean.core.event import BaseEvent
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    ConfigurationError,
    NotSupportedError,
)
from protean.exceptions import ValidationError as ProteanValidationError
from protean.fields.association import HasMany, HasOne, Reference
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    check_computed_methods,
    computed_fields,
    find_computed_value_object,
    refuse_computed_assignment,
)
from protean.fields.legal_types import refuse_association_field
from protean.fields.resolved import (
    ResolvedField,
    serialize_custom_value,
    validation_error_from_pydantic,
)
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    adopt_mixin_declarations,
    fill_time_roles,
    is_rebuilding,
    refuse_init_false,
    refuse_reserved_field_name,
    resolve_fieldspecs,
    time_role_fields,
)
from protean.utils import (
    DomainObjects,
    _derive_element_class,
    _refuse_positional,
    fqn,
    inflection,
)
from protean.utils.class_form import (
    FRAMEWORK_BUILT,
    check_held,
    check_not_pending,
)
from protean.utils.container import DerivedDefault, Element, OptionsMixin
from protean.utils.element_metaclass import ElementModelMetaclass
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
)
from protean.utils.from_dict import build_from_dict, build_stored_value
from protean.utils.globals import _domain_now, current_domain
from protean.utils.mixins import HandlerMixin
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    _field_value,
    _is_computed,
)
from protean.utils.reflection import fields as get_fields

if TYPE_CHECKING:
    from protean.core.command import BaseCommand
    from protean.core.query import BaseQuery
    from protean.domain import Domain
    from protean.server.subscription.profiles import (
        SubscriptionProfile,
        SubscriptionType,
    )

logger = logging.getLogger(__name__)


def _resolve_correlation_value(
    event: Union["BaseCommand", BaseEvent, "BaseQuery[Any]"],
    correlate_spec: str | dict[str, str],
) -> str:
    """Return the correlation value of ``event`` as a string.

    Args:
        event: The message that carries the correlation value.
        correlate_spec: A field name that the event and the process manager
            share, or a dict ``{pm_field: event_field}``.
    """
    if isinstance(correlate_spec, str):
        return str(getattr(event, correlate_spec))
    elif isinstance(correlate_spec, dict):
        event_field = next(iter(correlate_spec.values()))
        return str(getattr(event, event_field))
    else:
        raise ConfigurationError(f"Invalid correlate spec: {correlate_spec}")


def transition_event_name(pm_cls: type[Any]) -> str:
    """Return the class name of the transition event of ``pm_cls``."""
    return f"_{pm_cls.__name__}Transition"


def _generate_pm_transition_event(pm_cls: type[Any]) -> type[BaseEvent]:
    """Create the transition event class of ``pm_cls``.

    The event records the full field state of the process manager after each
    handler runs. Protean rebuilds the process manager from these events.
    """
    ns: dict[str, Any] = {
        "__annotations__": {
            "state": dict,
            "handler_name": str,
            "is_complete": bool,
        },
        "is_complete": False,
        FRAMEWORK_BUILT: True,
    }

    # ``type(...)`` has the return type ``type``. The cast narrows it to
    # ``type[BaseEvent]``, which the ``BaseEvent`` base guarantees.
    event_cls = cast(
        "type[BaseEvent]",
        type(
            transition_event_name(pm_cls),
            (BaseEvent,),
            ns,
        ),
    )

    return event_cls


class BaseProcessManager(
    Element, BaseModel, HandlerMixin, OptionsMixin, metaclass=ElementModelMetaclass
):
    """Base class for process managers, which coordinate a business process across aggregates.

    A process manager handles events from several aggregate streams and keeps
    its own state between them. Each handler names a ``correlate`` field, and
    Protean sends the event to the process manager instance with that
    correlation value. A handler issues commands to move the process forward.
    After each handler method runs, the process manager saves its state as a
    transition event in the event store. See the Process Managers guide for a
    walk-through.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | The class is a base for other process managers and cannot be instantiated. |
    | ``stream_category`` | ``str`` | Class name in snake case | The stream category that holds the process manager's transition events. Protean adds the domain prefix. |
    | ``stream_categories`` | ``list`` | From ``aggregates`` | Stream categories to subscribe to. A value without ``::`` gets the domain prefix. Without it or ``aggregates``, Protean uses the categories of the aggregates whose events the handlers take. |
    | ``aggregates`` | ``list`` | ``[]`` | Aggregate classes whose events the process manager handles. Protean derives ``stream_categories`` from them. |
    | ``sequential_by`` | ``bool`` | ``None`` | With ``True``, Protean partitions each subscribed category by the field that each handler's ``correlate`` names. Two events for one process manager instance then never run at the same time. Events within one category and priority lane run in order. Events from different categories have no fixed order. Partitioning applies only to a stream subscription on a broker that can partition streams. ``None`` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
    | ``subscription_type`` | ``SubscriptionType`` or ``str`` | ``None`` | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. ``None`` uses ``server.default_subscription_type``. |
    | ``subscription_profile`` | ``SubscriptionProfile`` or ``str`` | ``None`` | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from ``[server.profiles]``. |
    | ``subscription_config`` | ``dict`` | ``{}`` | Custom configuration overrides that take precedence over profile defaults. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this process manager. |

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values for the process manager.

    Raises:
        TypeError: A positional argument is passed.

    Example::

        @domain.process_manager(stream_categories=["ecommerce::order", "ecommerce::payment"])
        class OrderFulfillmentPM:
            order_id: OrderId | None = None
            status: str = "new"

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_order_placed(self, event: OrderPlaced) -> None:
                self.order_id = event.order_id
                self.status = "awaiting_payment"
                current_domain.process(RequestPayment(order_id=event.order_id))

            @handle(PaymentConfirmed, correlate="order_id")
            def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
                self.status = "completed"
                self.mark_as_complete()
    """

    element_type: ClassVar[DomainObjects] = DomainObjects.PROCESS_MANAGER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            stream_category: str | None = None,
            stream_categories: list[str] | None = None,
            aggregates: list[type] | None = None,
            sequential_by: bool | None = None,
            subscription_type: "SubscriptionType | str | None" = None,
            subscription_profile: "SubscriptionProfile | str | None" = None,
            subscription_config: dict[str, Any] | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._init_process_manager_subclass()

    @classmethod
    def _init_process_manager_subclass(cls) -> None:
        refuse_reserved_field_name(cls)
        setattr(cls, _FIELDS, {})

        adopt_mixin_declarations(cls)
        check_computed_methods(cls)
        for name, value in vars(cls).items():
            refuse_association_field(
                cls.__name__, DomainObjects.PROCESS_MANAGER, name, value
            )

        # Resolve FieldSpec declarations before Pydantic processes annotations
        cls._resolve_fieldspecs()

    model_config = ConfigDict(
        validate_assignment=True,
        validate_default=True,
        extra="forbid",
        # An association field reaches ``__init_subclass__``, which refuses it.
        ignored_types=(
            FieldSpec,
            _FieldDeclaration,
            computed,
            HasOne,
            HasMany,
            Reference,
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

    _version: int = PrivateAttr(default=-1)
    _is_complete: bool = PrivateAttr(default=False)
    _correlation_value: str | None = PrivateAttr(default=None)
    # ``False`` until the build ends. ``__setattr__`` checks a model field write
    # only once it is set, so the build writes defaults and stored state freely.
    _initialized: bool = PrivateAttr(default=False)

    # ``_setup_process_managers`` sets this to the generated transition event class.
    _transition_event_cls: ClassVar[type[BaseEvent] | None] = None

    # The factory sets this when ``stream_categories`` comes from
    # ``aggregates``, and ``Domain.init()`` then reads the categories again from
    # the aggregates.
    _stream_categories_from_aggregates: ClassVar[bool] = False

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseProcessManager:
            raise NotSupportedError("BaseProcessManager cannot be instantiated")
        # Here and not in ``__init__``, so ``model_construct`` checks too.
        if not cls.meta_.abstract:
            check_held(cls)
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        (
            "stream_category",
            DerivedDefault(lambda cls: inflection.underscore(cls.__name__)),
        ),
        # The default reads ``aggregates`` through ``getattr``, so the order of
        # this list does not matter.
        (
            "stream_categories",
            DerivedDefault(
                lambda cls: [
                    aggregate.meta_.stream_category
                    for aggregate in getattr(cls.meta_, "aggregates", [])
                ]
            ),
        ),
        ("aggregates", []),
        # On event and command handlers, ``sequential_by`` names a field. A
        # process manager already names its partition key in its ``correlate``
        # specs, so here it is a boolean.
        ("sequential_by", None),
        ("subscription_type", None),
        ("subscription_profile", None),
        ("subscription_config", {}),
        ("suppress_checks", ()),
    ]

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        resolve_fieldspecs(cls)

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)

        fields_dict: dict[str, ResolvedField] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        fields_dict.update(computed_fields(cls))
        setattr(cls, _FIELDS, fields_dict)

        if not cls.meta_.abstract:
            cls.__track_id_field()

    @classmethod
    def __track_id_field(cls) -> None:
        """Find the field marked ``identifier=True`` and record its name."""
        id_fld = next(
            (
                field
                for _, field in getattr(cls, _FIELDS, {}).items()
                if getattr(field, "identifier", False)
            ),
            None,
        )
        if id_fld is not None:
            setattr(cls, _ID_FIELD_NAME, id_fld.field_name)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        if self.meta_.abstract is True:
            raise NotSupportedError(
                f"{self.__class__.__name__} class has been marked abstract"
                f" and cannot be instantiated"
            )
        if not is_rebuilding():
            refuse_init_false(type(self), kwargs)
            fill_time_roles(type(self), kwargs)

        try:
            super().__init__(**kwargs)
        except ValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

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
        time field or an ``auto()`` field is absent. Any other absent field takes
        its default or the value of its factory, and a required field with
        neither raises.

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
                or ``@computed`` field. Rebuild mode refuses every underscore key
                and an absent value that it does not generate. One error
                holds the failures of the whole tree. It leaves out the field
                checks of the outer class when code of that class, such as a
                validator, raises anything other than ``ValidationError`` on the
                incomplete values.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    def mark_as_complete(self) -> None:
        """End the process for this instance, so it handles no further events."""
        self._is_complete = True

    def to_dict(self) -> dict[str, Any]:
        """Return the public field values as a dict."""
        result: dict[str, Any] = {}
        for fname, shim in getattr(self, _FIELDS, {}).items():
            if fname.startswith("_"):
                continue
            result[fname] = shim.as_dict(_field_value(self, fname))
        return result

    @override
    def __eq__(self, other: object) -> bool:
        """Return True for the same class and the same correlation value.

        An instance with no correlation value equals only itself.
        """
        if type(other) is not type(self):
            return False
        if self._correlation_value is None:
            return self is other
        return self._correlation_value == cast(Self, other)._correlation_value

    @override
    def model_post_init(self, context: Any, /) -> None:
        super().model_post_init(context)
        self._initialized = True

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)
        if name not in type(self).model_fields:
            super().__setattr__(name, value)
            return
        if getattr(self, "_initialized", False):
            refuse_frozen_assignment(self, name)
            check_status_assignment(self, name, getattr(self, name, None), value)
        try:
            super().__setattr__(name, value)
        except ValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

    @override
    def __delattr__(self, name: str) -> None:
        refuse_computed_assignment(self, name)
        if name in type(self).model_fields and getattr(self, "_initialized", False):
            refuse_frozen_assignment(self, name)
        super().__delattr__(name)

    @override
    def __hash__(self) -> int:
        if self._correlation_value is None:
            return id(self)
        return hash(self._correlation_value)

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    @override
    def __str__(self) -> str:
        return "{} object ({})".format(
            self.__class__.__name__,
            f"{self.to_dict()}",
        )

    @classmethod
    @override
    def _handle(
        cls, item: Union[Message, "BaseCommand", BaseEvent, "BaseQuery[Any]"]
    ) -> Any:
        """Run each matching handler on the instance that the message correlates to.

        For each handler, the process manager loads the instance from its event
        store stream, or creates it for a ``start`` handler. It skips the
        message when no instance exists or the instance is complete. After the
        handler runs, it saves the new state as a transition event in its own
        stream.
        """
        check_not_pending(cls)
        domain_object: BaseCommand | BaseEvent | BaseQuery[Any] = (
            item.to_domain_object() if isinstance(item, Message) else item
        )

        handlers = cls._handlers.get(
            domain_object.__class__.__type__
        ) or cls._handlers.get("$any")
        if not handlers:
            return None

        for handler_method in handlers:
            correlate_spec = getattr(handler_method, "_correlate", None)
            is_start = getattr(handler_method, "_start", False)
            is_end = getattr(handler_method, "_end", False)

            if correlate_spec is None:
                raise ConfigurationError(
                    f"Handler `{handler_method.__name__}` in Process Manager "
                    f"`{cls.__name__}` must specify a `correlate` parameter"
                )

            correlation_value = _resolve_correlation_value(
                domain_object, correlate_spec
            )

            pm_instance = cls._load_or_create(correlation_value, is_start)
            if pm_instance is None:
                logger.debug(
                    "Process Manager `%s` with correlation `%s` not found; "
                    "skipping event `%s`",
                    cls.__name__,
                    correlation_value,
                    domain_object.__class__.__name__,
                )
                continue

            if pm_instance._is_complete:
                logger.debug(
                    "Process Manager `%s` with correlation `%s` is already "
                    "complete; skipping event `%s`",
                    cls.__name__,
                    correlation_value,
                    domain_object.__class__.__name__,
                )
                continue

            with UnitOfWork():
                # The loop calls the original function and bypasses the unit of
                # work of the ``@handle`` wrapper. ``functools.wraps`` sets
                # ``__wrapped__``. The ``Callable`` type does not declare it, so
                # the code reads it with ``getattr``.
                wrapped = getattr(handler_method, "__wrapped__")
                wrapped(pm_instance, domain_object)

                if is_end:
                    pm_instance._is_complete = True

                cls._persist_transition(pm_instance, handler_method.__name__)

        return None

    @classmethod
    def _load_or_create(
        cls, correlation_value: str, is_start: bool
    ) -> Optional["BaseProcessManager"]:
        """Load the instance from its event store stream, or create it when ``is_start`` is true.

        Returns:
            The instance, or ``None`` when the stream is empty and ``is_start``
            is false.
        """
        stream_name = f"{cls.meta_.stream_category}-{correlation_value}"
        store = current_domain.event_store
        if store._adapter is None:
            raise ConfigurationError("Event store is not configured")
        messages = list(store.read_all(stream_name))

        if messages:
            return cls._from_transitions(messages, correlation_value)
        elif is_start:
            pm = cls.__new__(cls)
            object.__setattr__(pm, "__dict__", {})
            object.__setattr__(pm, "__pydantic_extra__", None)
            object.__setattr__(pm, "__pydantic_fields_set__", set())
            object.__setattr__(
                pm,
                "__pydantic_private__",
                {
                    "_version": -1,
                    "_is_complete": False,
                    "_correlation_value": correlation_value,
                    "_initialized": False,
                },
            )

            # ``vars(pm)`` is the ``__dict__`` installed above. Writes through it
            # are typed as ``dict[str, Any]``. ``pm.__dict__`` is typed as a
            # read-only ``MappingProxyType``.
            pm_dict = vars(pm)

            defaults: dict[str, Any] = {}
            for fname, finfo in cls.model_fields.items():
                pm_dict[fname] = None
                if finfo.default is not PydanticUndefined:
                    defaults[fname] = finfo.default
                elif finfo.default_factory is not None:
                    # Pydantic types ``default_factory`` as a 0-arg or a 1-arg
                    # (validated data) callable. Protean uses only the 0-arg
                    # form, so the cast allows a call without arguments.
                    default_factory = cast(Callable[[], Any], finfo.default_factory)
                    defaults[fname] = default_factory()

            # A time role's model default is an unvalidated ``None``, so both
            # roles take one clock reading in its place.
            for fname in time_role_fields(cls):
                defaults.pop(fname, None)
            fill_time_roles(cls, defaults)

            id_field_name = getattr(cls, _ID_FIELD_NAME, None)
            if id_field_name:
                defaults.pop(id_field_name, None)
                pm_dict[id_field_name] = correlation_value

            cls._apply_defaults(pm, defaults)
            pm._initialized = True
            return pm
        else:
            return None

    @staticmethod
    def _apply_defaults(pm: "BaseProcessManager", defaults: dict[str, Any]) -> None:
        """Validate each default in ``defaults`` and write the result to ``pm``.

        Raises:
            ValidationError: A default fails its field's validation. ``messages``
                holds every failing field.
        """
        errors: dict[str, list[str]] = {}
        codes: list[str] = []
        for fname, value in defaults.items():
            try:
                setattr(pm, fname, value)
            except ProteanValidationError as e:
                errors.update(cast(dict[str, list[str]], e.messages))
                codes.extend(e.codes)

        # Assignment marks each field as set. A new instance has no fields set
        # by the caller, as ``__init__`` with no arguments leaves it.
        object.__setattr__(pm, "__pydantic_fields_set__", set())

        if errors:
            raise ProteanValidationError(errors, codes=codes)

    @classmethod
    def _from_transitions(
        cls, messages: list[Message], correlation_value: str
    ) -> "BaseProcessManager":
        """Rebuild an instance from the transition events in ``messages``."""
        pm = cls.__new__(cls)
        object.__setattr__(pm, "__dict__", {})
        object.__setattr__(pm, "__pydantic_extra__", None)
        object.__setattr__(pm, "__pydantic_fields_set__", set())
        object.__setattr__(
            pm,
            "__pydantic_private__",
            {
                "_version": -1,
                "_is_complete": False,
                "_correlation_value": correlation_value,
                "_initialized": False,
            },
        )

        # ``vars(pm)`` is the ``__dict__`` installed above, typed as
        # ``dict[str, Any]`` for writes.
        pm_dict = vars(pm)

        for fname in cls.model_fields:
            pm_dict[fname] = None

        for message in messages:
            domain_obj = message.to_domain_object()
            # ``state`` and ``is_complete`` are fields of the generated
            # ``_<PM>Transition`` event. The base event does not declare them.
            state: dict[str, Any] = getattr(domain_obj, "state")
            for key, value in state.items():
                if key in cls.model_fields:
                    pm_dict[key] = value
            pm._version += 1
            if getattr(domain_obj, "is_complete"):
                pm._is_complete = True

        # A transition stored before the class declared its identifier field
        # holds none, so the field takes the correlation value, as a new instance does.
        id_field_name = getattr(cls, _ID_FIELD_NAME, None)
        if id_field_name and pm_dict.get(id_field_name) is None:
            pm_dict[id_field_name] = correlation_value

        # The stored state is JSON, so a date, a datetime or a decimal comes
        # back as a string. Assigning through the model converts it to the
        # field's type. A value that no longer validates, such as one written
        # before the field's type changed, is kept as stored so the PM still loads.
        # ``BaseModel.__setattr__`` skips the frozen and transition checks,
        # because the rebuild restores a state the process manager already
        # reached. It also keeps a subclass's own ``__setattr__`` out of the rebuild.
        # A value object field takes no dict, so ``build_stored_value`` builds each
        # stored one first.
        for fname, value in list(pm_dict.items()):
            if value is None:
                continue
            with contextlib.suppress(ValidationError):
                BaseModel.__setattr__(pm, fname, build_stored_value(cls, fname, value))

        pm._initialized = True
        return pm

    @classmethod
    def _persist_transition(
        cls, pm_instance: "BaseProcessManager", handler_name: str
    ) -> None:
        """Append the field state of ``pm_instance`` to its stream as a transition event.

        The event also records ``handler_name``, the handler that caused the
        transition.
        """
        # The transition event is the process manager's save.
        refreshed = time_role_fields(cls, "save")
        if refreshed:
            now = _domain_now()
            for fname in refreshed:
                setattr(pm_instance, fname, now)

        # The transition event stores the state as JSON, and its checksum is
        # computed over it, so every field value must be JSON-safe.
        fields = get_fields(cls)
        state: dict[str, Any] = {
            fname: _state_value(fields[fname], _field_value(pm_instance, fname))
            for fname in fields
            if fname in cls.model_fields or _is_computed(cls, fname)
        }

        transition_cls = cls._transition_event_cls
        if transition_cls is None:
            raise ConfigurationError(
                f"Process Manager `{cls.__name__}` has no transition event class. "
                f"Ensure domain.init() has been called."
            )

        # The expected version is the stream's current version, so read it
        # before the increment.
        expected_version = pm_instance._version
        pm_instance._version += 1
        stream_name = f"{cls.meta_.stream_category}-{pm_instance._correlation_value}"
        event_id = f"{stream_name}-{pm_instance._version}"

        headers = MessageHeaders(
            id=event_id,
            type=transition_cls.__type__,
            stream=stream_name,
        )

        transition_payload = {
            "state": state,
            "handler_name": handler_name,
            "is_complete": pm_instance._is_complete,
        }

        envelope = MessageEnvelope.build(transition_payload)

        domain_meta = DomainMeta(
            fqn=fqn(transition_cls),
            kind="EVENT",
            stream_category=cls.meta_.stream_category,
            version=getattr(transition_cls, "__version__", 1),
            sequence_id=str(pm_instance._version),
            expected_version=expected_version,
        )

        metadata = Metadata(
            headers=headers,
            envelope=envelope,
            domain=domain_meta,
        )

        # The event store checks ``_expected_version`` for optimistic
        # concurrency control.
        transition_event = transition_cls(
            **transition_payload,
            _metadata=metadata,
            _expected_version=expected_version,
        )

        current_domain.event_store.append(transition_event)


def _state_value(field: Any, value: Any) -> Any:
    """Return the JSON form in which a transition event stores ``value`` of ``field``."""
    if find_computed_value_object(field._python_type) is not None:
        # Pydantic writes the model fields of a value object, which leave out
        # its ``@computed`` fields.
        return field.as_dict(value)
    return to_jsonable_python(serialize_custom_value(field, value))


def process_manager_factory[T: OptionsMixin](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build a process manager class from ``element_cls`` and the decorator options."""
    element_cls = _derive_element_class(element_cls, BaseProcessManager, **opts)
    cast("type[BaseProcessManager]", element_cls)._stream_categories_from_aggregates = (
        "stream_categories" not in opts
    )

    element_cls.meta_.stream_category = (
        f"{domain.normalized_name}::{element_cls.meta_.stream_category}"
    )

    prefixed: list[str] = []
    for sc in element_cls.meta_.stream_categories:
        if "::" not in sc:
            prefixed.append(f"{domain.normalized_name}::{sc}")
        else:
            prefixed.append(sc)
    element_cls.meta_.stream_categories = prefixed

    return element_cls

"""Build the handler maps that route commands, events and queries to methods."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol, cast

from protean._deprecation import external_stacklevel, warn_from_registry
from protean.core.command import BaseCommand
from protean.core.command_handler import derive_command_stream_category
from protean.core.event import BaseEvent
from protean.core.process_manager import _generate_pm_transition_event
from protean.core.query import BaseQuery
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, fqn

if TYPE_CHECKING:
    from protean.core.event_handler import BaseEventHandler
    from protean.core.process_manager import BaseProcessManager
    from protean.core.projector import BaseProjector
    from protean.domain import Domain
    from protean.utils.container import OptionsMixin


logger = logging.getLogger(__name__)


class HandlerMethod(Protocol):
    """Structural type for a method decorated with ``@handle`` or ``@read``.

    The decorators in ``protean.utils.mixins`` set ``_target_cls`` on the method,
    and ``@handle`` also sets ``_start``, ``_correlate`` and ``_end``.
    ``_target_cls`` holds the target command, event or query class, or the
    string ``"$any"`` for a wildcard event handler. Check it with
    ``inspect.isclass`` before reading a class-only attribute.
    """

    _target_cls: type[Any] | str

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """Run the decorated handler method."""
        ...


def _is_handler_method(method_name: str, method: object) -> bool:
    return not (
        method_name.startswith("__") and method_name.endswith("__")
    ) and hasattr(method, "_target_cls")


def _discover_handler_methods(cls: type) -> list[tuple[str, HandlerMethod]]:
    # The cast holds because ``_is_handler_method`` checks for ``_target_cls``.
    return [
        (name, cast("HandlerMethod", method))
        for name, method in inspect.getmembers(cls, predicate=inspect.isroutine)
        if _is_handler_method(name, method)
    ]


# A handler copies its aggregate's stream category at registration, when the
# aggregate may not be registered yet or may carry another domain's prefix.
# ``init()`` copies the category again from each aggregate this domain registered.
# For any other aggregate the handler keeps the category its factory set.


def _is_registered(domain: Domain, aggregate_cls: type) -> bool:
    record = domain._domain_registry._elements[DomainObjects.AGGREGATE.value].get(
        fqn(aggregate_cls)
    )
    return record is not None and record.cls is aggregate_cls


def _refresh_event_handler_category(
    domain: Domain, handler_cls: type[BaseEventHandler]
) -> None:
    part_of = handler_cls.meta_.part_of
    if handler_cls._stream_category_from_aggregate and _is_registered(domain, part_of):
        handler_cls.meta_.stream_category = part_of.meta_.stream_category


def _second_any_method_error(
    handler_cls: type[BaseEventHandler], first_name: str, second_name: str
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Event handler `{handler_cls.__name__}` has more than one `$any` method: "
        f'`{first_name}` and `{second_name}`. Keep one `@handle("$any")` method.'
    )


def _wire_event_handler_methods(handler_cls: type[BaseEventHandler]) -> None:
    # The attribute name, because an alias shares its function's ``__name__``.
    any_method_name: str | None = None
    for method_name, method in _discover_handler_methods(handler_cls):
        if method._target_cls == "$any":
            if any_method_name is not None:
                raise _second_any_method_error(
                    handler_cls, any_method_name, method_name
                )
            any_method_name = method_name
            handler_cls._handlers["$any"] = {method}
        else:
            event_type = (
                method._target_cls.__type__
                if inspect.isclass(method._target_cls)
                and issubclass(method._target_cls, BaseEvent)
                else method._target_cls
            )
            handler_cls._handlers.setdefault(event_type, set()).add(method)


def _refresh_aggregate_categories(
    domain: Domain, handler_cls: type[BaseProjector | BaseProcessManager]
) -> None:
    if not handler_cls._stream_categories_from_aggregates:
        return
    aggregates = handler_cls.meta_.aggregates
    if not aggregates:
        # An earlier ``init()`` may have filled a process manager's list from its
        # handled events. Emptying it lets ``_infer_stream_categories`` run again.
        handler_cls.meta_.stream_categories = []
        return
    # The factory built the list from ``aggregates`` in order, so the indexes match.
    handler_cls.meta_.stream_categories = [
        aggregate.meta_.stream_category
        if _is_registered(domain, aggregate)
        else category
        for aggregate, category in zip(
            aggregates, handler_cls.meta_.stream_categories, strict=True
        )
    ]


class _PartitionKeyMap:
    """Map of stream category to partition key that rejects a conflicting key.

    ``_record`` raises ``IncorrectUsageError`` when a category already has a
    different key.
    """

    def __init__(self) -> None:
        self.keys: dict[str, str] = {}
        # Names the first declarer of each category in the conflict message.
        self._declared_by: dict[str, str] = {}

    def _record(self, category: str, field: str, element_name: str) -> None:
        existing = self.keys.get(category)
        if existing is not None and existing != field:
            raise IncorrectUsageError(
                f"Stream category `{category}` is partitioned by conflicting "
                f"keys: `{existing}` (from `{self._declared_by[category]}`) and "
                f"`{field}` (from `{element_name}`). A category can be "
                f"partitioned by only one key (ADR-0028)."
            )
        self.keys[category] = field
        self._declared_by.setdefault(category, element_name)


class HandlerConfigurator:
    """Build the handler maps of a domain's handler classes.

    ``Domain.__init__()`` creates one. ``Domain.init()`` calls its setup methods.

    Args:
        domain: The domain whose registered elements it configures.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain

    def setup_command_handlers(self) -> None:
        """Rebuild each command handler's map from its ``@handle`` methods.

        First sets each handler's ``stream_category`` from its aggregate's
        current category, when this domain registered the aggregate. Rejects a
        target that is not a ``BaseCommand`` subclass, a command with no
        aggregate or with a different aggregate from the handler's, and a second
        handler for one command.
        """
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.COMMAND_HANDLER.value].values():
            part_of = element.cls.meta_.part_of
            if _is_registered(self._domain, part_of):
                element.cls.meta_.stream_category = derive_command_stream_category(
                    part_of
                )
            element.cls._handlers.clear()

            for method_name, method in _discover_handler_methods(element.cls):
                target_cls = self._validate_command_handler_method(
                    method_name, method, element.cls
                )

                command_type = (
                    target_cls.__type__
                    if issubclass(target_cls, BaseCommand)
                    else target_cls
                )

                if command_type in element.cls._handlers:
                    raise NotSupportedError(
                        f"Command {target_cls.__name__} cannot be handled by multiple handlers"
                    )

                element.cls._handlers[command_type] = {method}

    @staticmethod
    def _validate_command_handler_method(
        method_name: str, method: HandlerMethod, handler_cls: type[OptionsMixin]
    ) -> type[BaseCommand]:
        target_cls = method._target_cls
        if not inspect.isclass(target_cls) or not issubclass(target_cls, BaseCommand):
            raise IncorrectUsageError(
                f"Method `{method_name}` in Command Handler `{handler_cls.__name__}` "
                "is not associated with a command"
            )

        if not target_cls.meta_.part_of:
            raise IncorrectUsageError(
                f"Command `{target_cls.__name__}` in Command Handler `{handler_cls.__name__}` "
                "is not associated with an aggregate"
            )

        if target_cls.meta_.part_of != handler_cls.meta_.part_of:
            raise IncorrectUsageError(
                f"Command `{target_cls.__name__}` in Command Handler `{handler_cls.__name__}` "
                "is not associated with the same aggregate as the Command Handler"
            )

        return target_cls

    def setup_event_handlers(self) -> None:
        """Rebuild each event handler's map from its ``@handle`` methods.

        First sets ``stream_category`` from the aggregate's current category,
        when this domain registered the aggregate and the handler sets no
        category of its own. A method can target an event class or the ``$any``
        wildcard. Several methods can handle one event type. A class can have
        one ``$any`` method, and a second one raises ``IncorrectUsageError``.
        """
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.EVENT_HANDLER.value].values():
            _refresh_event_handler_category(self._domain, element.cls)
            element.cls._handlers.clear()

            _wire_event_handler_methods(element.cls)

    def setup_projectors(self) -> None:
        """Rebuild each projector's map from its ``@handle`` methods.

        First sets ``stream_categories`` from the current categories of the
        ``aggregates`` this domain registered, unless the projector sets its
        own. Rejects a method whose target is not an event class.
        """
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.PROJECTOR.value].values():
            _refresh_aggregate_categories(self._domain, element.cls)
            element.cls._handlers.clear()

            for method_name, method in _discover_handler_methods(element.cls):
                if not inspect.isclass(method._target_cls) or not issubclass(
                    method._target_cls, BaseEvent
                ):
                    raise IncorrectUsageError(
                        f"Projector method `{method_name}` in `{element.cls.__name__}` "
                        "is not associated with an event"
                    )

                event_type = (
                    method._target_cls.__type__
                    if issubclass(method._target_cls, BaseEvent)
                    else method._target_cls
                )

                element.cls._handlers.setdefault(event_type, set()).add(method)

    def setup_process_managers(self) -> None:
        """Rebuild each process manager's handler map.

        First sets ``stream_categories`` from the current categories of the
        ``aggregates`` this domain registered, unless the process manager sets
        its own. Also registers
        each process manager's transition event. A process manager left with no
        stream categories gets those of its handled events.
        """
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.PROCESS_MANAGER.value].values():
            pm_cls = element.cls
            _refresh_aggregate_categories(self._domain, pm_cls)
            pm_cls._handlers.clear()
            self._wire_process_manager_handlers(pm_cls)

            self._register_transition_event(pm_cls, _generate_pm_transition_event)

            if not pm_cls.meta_.stream_categories:
                self._infer_stream_categories(pm_cls)

    def _wire_process_manager_handlers(self, pm_cls: type[BaseProcessManager]) -> None:
        has_start = False

        for method_name, method in _discover_handler_methods(pm_cls):
            if not inspect.isclass(method._target_cls) or not issubclass(
                method._target_cls, BaseEvent
            ):
                raise IncorrectUsageError(
                    f"Process Manager method `{method_name}` in `{pm_cls.__name__}` "
                    "is not associated with an event"
                )

            if not getattr(method, "_correlate", None):
                raise IncorrectUsageError(
                    f"Handler `{method_name}` in Process Manager "
                    f"`{pm_cls.__name__}` must specify a `correlate` parameter"
                )

            if getattr(method, "_start", False):
                has_start = True

            event_type = (
                method._target_cls.__type__
                if issubclass(method._target_cls, BaseEvent)
                else method._target_cls
            )

            pm_cls._handlers.setdefault(event_type, set()).add(method)

        if not has_start:
            raise IncorrectUsageError(
                f"Process Manager `{pm_cls.__name__}` must have at least "
                f"one handler with `start=True`"
            )

    def _register_transition_event(
        self,
        pm_cls: type[BaseProcessManager],
        generator_fn: Callable[[type[BaseProcessManager]], type[BaseEvent]],
    ) -> None:
        transition_cls = generator_fn(pm_cls)

        self._domain._register_framework_element(
            transition_cls,
            internal=True,
            auto_generated=True,
            part_of=pm_cls,
        )

        type_string = (
            f"{self._domain.camel_case_name}."
            f"{transition_cls.__name__}."
            f"v{getattr(transition_cls, '__version__', 1)}"
        )
        transition_cls.__type__ = type_string
        self._domain._events_and_commands[type_string] = transition_cls

        pm_cls._transition_event_cls = transition_cls

    @staticmethod
    def _infer_stream_categories(pm_cls: type[BaseProcessManager]) -> None:
        """Set the stream categories to those of the handled events' aggregates."""
        inferred_categories: set[str] = set()
        for _, method in _discover_handler_methods(pm_cls):
            if inspect.isclass(method._target_cls):
                target: type[Any] = method._target_cls
                if hasattr(target, "meta_") and hasattr(target.meta_, "part_of"):
                    part_of = target.meta_.part_of
                    if part_of and hasattr(part_of, "meta_"):
                        inferred_categories.add(part_of.meta_.stream_category)

        pm_cls.meta_.stream_categories = list(inferred_categories)

    def set_query_type(self) -> None:
        """Set ``__type__`` on each registered query, for routing to its handler."""
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.QUERY.value].values():
            type_string = f"{self._domain.camel_case_name}.{element.cls.__name__}"
            element.cls.__type__ = type_string

    def setup_query_handlers(self) -> None:
        """Rebuild each query handler's map from its ``@read`` methods.

        Rejects a ``@handle`` method, a target that is not a ``BaseQuery``
        subclass, a query with no projection or with a different projection
        from the handler's, and a second handler for one query.
        """
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.QUERY_HANDLER.value].values():
            element.cls._handlers.clear()

            for method_name, method in _discover_handler_methods(element.cls):
                target_cls = self._validate_query_handler_method(
                    method_name, method, element.cls
                )

                query_type = target_cls.__type__

                if query_type in element.cls._handlers:
                    raise NotSupportedError(
                        f"Query {target_cls.__name__} cannot be handled "
                        f"by multiple handlers"
                    )

                element.cls._handlers[query_type] = {method}

    def validate_sequential_by(self) -> None:
        """Validate ``sequential_by`` handlers and build the partition-key map.

        Checks every event handler, projector, command handler and process
        manager that sets ``sequential_by``. The resulting map of stream
        category to partition key is stored on ``domain._partition_keys``.
        Broker support is checked separately, in
        :meth:`validate_sequential_by_capabilities`.

        Raises:
            IncorrectUsageError: If a handled event or command does not declare
                the partition field (for a process manager, the field its
                ``correlate`` spec names), or if two handlers ask for different
                keys on the same stream category.
        """
        registry = self._domain._domain_registry
        # A fresh map, so a re-init keeps no stale entries.
        partitions = _PartitionKeyMap()

        for kind in (DomainObjects.EVENT_HANDLER, DomainObjects.PROJECTOR):
            for element in registry._elements[kind.value].values():
                self._record_event_consumer_partitions(element.cls, partitions)

        for element in registry._elements[DomainObjects.COMMAND_HANDLER.value].values():
            self._record_command_handler_partitions(element.cls, partitions)

        for element in registry._elements[DomainObjects.PROCESS_MANAGER.value].values():
            self._record_process_manager_partitions(element.cls, partitions)

        self._domain._partition_keys = partitions.keys

    def _record_event_consumer_partitions(
        self, consumer_cls: type[Any], partitions: _PartitionKeyMap
    ) -> None:
        """Record an event consumer's ``sequential_by`` field for its categories."""
        key = getattr(consumer_cls.meta_, "sequential_by", None)
        if key is None:
            return
        self._assert_field_name_key(key, consumer_cls)
        for _, method in _discover_handler_methods(consumer_cls):
            target = method._target_cls
            if inspect.isclass(target) and issubclass(target, BaseEvent):
                self._assert_partition_field(target, key, consumer_cls, "Event")
                category = self._event_published_category(target)
                if category is not None:
                    partitions._record(category, key, consumer_cls.__name__)

    def _record_command_handler_partitions(
        self, handler_cls: type[Any], partitions: _PartitionKeyMap
    ) -> None:
        """Record a command handler's ``sequential_by`` field for its category."""
        key = getattr(handler_cls.meta_, "sequential_by", None)
        if key is None:
            return
        self._assert_field_name_key(key, handler_cls)
        for _, method in _discover_handler_methods(handler_cls):
            target = method._target_cls
            if inspect.isclass(target) and issubclass(target, BaseCommand):
                self._assert_partition_field(target, key, handler_cls, "Command")
        partitions._record(handler_cls.meta_.stream_category, key, handler_cls.__name__)

    def _record_process_manager_partitions(
        self, pm_cls: type[Any], partitions: _PartitionKeyMap
    ) -> None:
        """Record each handled event's ``correlate`` field as its partition key.

        A process manager's ``sequential_by`` is a boolean opt-in.
        """
        key = getattr(pm_cls.meta_, "sequential_by", None)
        if key is None:
            return
        key = self._coerce_boolean_key(key, pm_cls)
        if not key:
            return
        for _, method in _discover_handler_methods(pm_cls):
            # ``setup_process_managers`` runs earlier in ``_prepare`` and rejects
            # a non-event target.
            target = cast("type[BaseEvent]", method._target_cls)
            field = self._correlate_field(getattr(method, "_correlate", None))
            if field is None:
                raise IncorrectUsageError(
                    f"Process Manager `{pm_cls.__name__}` sets "
                    f"`sequential_by=True` but handler for "
                    f"`{target.__name__}` has no usable `correlate` field "
                    f"to partition by (ADR-0028)."
                )
            self._assert_partition_field(target, field, pm_cls, "Event")
            category = self._event_published_category(target)
            if category is not None:
                partitions._record(category, field, pm_cls.__name__)

    def validate_sequential_by_capabilities(self) -> None:
        """Reject ``sequential_by`` handlers when the broker cannot partition streams.

        A ``sequential_by`` handler is rejected at registration when its target
        broker does not advertise ``STREAM_PARTITIONING`` (ADR-0028 decision 8).
        The single-threaded inline broker is accepted, because it processes
        messages in submission order.

        Call it from ``Domain.init()`` after adapters are initialized, because it
        needs a live broker. ``check()`` initializes no adapters and skips it.

        Raises:
            IncorrectUsageError: The outbox broker does not advertise
                ``STREAM_PARTITIONING``. When the outbox broker is not
                configured, the default broker is checked.
        """
        from protean.adapters.broker.inline import InlineBroker  # noqa: PLC0415
        from protean.port.broker import BrokerCapabilities  # noqa: PLC0415

        if not self._domain._partition_keys:
            return

        # The outbox applies the partition segment when it publishes. The outbox
        # broker must therefore support partitioning. Handlers consume from it
        # too.
        broker_name = self._domain.config.get("outbox", {}).get("broker", "default")
        broker = self._domain.brokers.get(broker_name) or self._domain.brokers.get(
            "default"
        )
        if broker is None:
            return

        if isinstance(broker._adapter, InlineBroker):
            return
        if BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities:
            return

        categories = ", ".join(sorted(self._domain._partition_keys))
        raise IncorrectUsageError(
            f"Broker `{broker.name}` does not advertise STREAM_PARTITIONING, "
            f"which `sequential_by` requires. Offending categories: "
            f"{categories} (ADR-0028)."
        )

    @staticmethod
    def _assert_field_name_key(key: Any, element_cls: type[Any]) -> None:
        """Raise unless *key* is a non-empty field name.

        Only process managers take the boolean form. Without this check a copied
        ``sequential_by=True`` fails with a confusing missing-field error.
        """
        if not isinstance(key, str) or not key:
            raise IncorrectUsageError(
                f"`{element_cls.__name__}` declares `sequential_by={key!r}`, "
                f"but it takes the name of a field on the handled messages, "
                f'such as `sequential_by="order_id"`. The boolean form '
                f"`sequential_by=True` is for process managers only (ADR-0028)."
            )

    @staticmethod
    def _coerce_boolean_key(key: Any, pm_cls: type[Any]) -> bool:
        """Return *key* as a boolean, with a deprecation warning when it is not one.

        A process manager partitions by its ``correlate`` fields, so it takes no
        field name. A truthy value such as ``sequential_by="order_id"`` still
        turns partitioning on. The value is stored back as a boolean. The IR then
        carries what the schema allows.
        """
        if isinstance(key, bool):
            return key
        warn_from_registry(
            "pm_sequential_by_non_boolean",
            f"`sequential_by={key!r}` on Process Manager `{pm_cls.__name__}`",
            stacklevel=external_stacklevel(),
        )
        pm_cls.meta_.sequential_by = bool(key)
        return bool(key)

    @staticmethod
    def _assert_partition_field(
        target_cls: type[Any], field_name: str, element_cls: type[Any], kind: str
    ) -> None:
        """Raise if *target_cls* has no field named *field_name*."""
        from protean.utils.reflection import fields  # noqa: PLC0415

        if field_name not in fields(target_cls):
            raise IncorrectUsageError(
                f"`{element_cls.__name__}` declares "
                f"`sequential_by='{field_name}'` but {kind} "
                f"`{target_cls.__name__}` has no field named `{field_name}` "
                f"(ADR-0028)."
            )

    @staticmethod
    def _event_published_category(event_cls: type[Any]) -> str | None:
        """Return the stream category of the event's aggregate, or None.

        The Unit of Work reads the same category from the event at commit. The map
        keys then match its lookup.
        """
        part_of = getattr(event_cls.meta_, "part_of", None)
        if part_of is not None and not isinstance(part_of, str):
            meta = getattr(part_of, "meta_", None)
            if meta is not None:
                return cast("str | None", getattr(meta, "stream_category", None))
        return None

    @staticmethod
    def _correlate_field(correlate_spec: str | dict[str, str] | None) -> str | None:
        """Return the event field of a ``correlate`` spec, or None."""
        if isinstance(correlate_spec, str):
            return correlate_spec
        if isinstance(correlate_spec, dict) and correlate_spec:
            return next(iter(correlate_spec.values()))
        return None

    @staticmethod
    def _validate_query_handler_method(
        method_name: str, method: HandlerMethod, handler_cls: type[OptionsMixin]
    ) -> type[BaseQuery[Any]]:
        if hasattr(method, "_start"):
            raise IncorrectUsageError(
                f"Method `{method_name}` in Query Handler "
                f"`{handler_cls.__name__}` is decorated with `@handle`, which "
                f"wraps execution in a UnitOfWork. Query Handler methods must "
                f"be stateless reads. Use `@read` to handle a query here, or "
                f"move this method to a Command or Event Handler if it handles "
                f"a command or event"
            )

        target_cls = method._target_cls
        if not inspect.isclass(target_cls) or not issubclass(target_cls, BaseQuery):
            raise IncorrectUsageError(
                f"Method `{method_name}` in Query Handler "
                f"`{handler_cls.__name__}` is not associated with a query"
            )

        if not target_cls.meta_.part_of:
            raise IncorrectUsageError(
                f"Query `{target_cls.__name__}` in Query Handler "
                f"`{handler_cls.__name__}` is not associated with a projection"
            )

        if target_cls.meta_.part_of != handler_cls.meta_.part_of:
            raise IncorrectUsageError(
                f"Query `{target_cls.__name__}` in Query Handler "
                f"`{handler_cls.__name__}` is not associated with the same "
                f"projection as the Query Handler"
            )

        return target_cls

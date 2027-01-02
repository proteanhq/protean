"""List the subscriptions an engine would build for a domain, without an engine."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import SubscriptionType
from protean.utils import DomainObjects
from protean.utils.dlq import command_dispatcher_name

if TYPE_CHECKING:
    from protean.domain import Domain


class PlannedSubscription(NamedTuple):
    """One subscription the engine would build for a handler."""

    handler_name: str
    element_type: DomainObjects
    subscription_type: SubscriptionType
    source: str
    """The setting that chose the subscription type."""
    needs_stream: bool = False
    """Whether the handler ignores its ``subscription_type`` setting."""


def planned_subscriptions(domain: Domain) -> list[PlannedSubscription]:
    """Return the subscriptions the engine would build for the domain's handlers.

    Broker subscribers are left out. Call it once the handlers have their stream
    categories.

    Raises:
        ConfigurationError: A handler or ``[server]`` names an unknown profile, or
            ``[server.profiles]`` is invalid.
    """
    registry = domain.registry
    resolver = ConfigResolver(domain)

    def plan(
        handler_cls: type[Any], element_type: DomainObjects
    ) -> PlannedSubscription:
        return PlannedSubscription(
            handler_cls.__name__,
            element_type,
            *resolver.subscription_type_choice(handler_cls.__name__, handler_cls.meta_),
        )

    planned = [
        plan(record.cls, DomainObjects.EVENT_HANDLER)
        for record in registry.event_handlers.values()
    ]
    # A dict keeps the order in which each category first appears.
    categories = {
        record.cls.meta_.stream_category: None
        for record in registry.command_handlers.values()
    }
    planned += [command_subscription(domain, category) for category in categories]
    for element_type, records in (
        (DomainObjects.PROJECTOR, registry.projectors),
        (DomainObjects.PROCESS_MANAGER, registry.process_managers),
    ):
        planned += [
            _partitioned(record.cls)
            if _reads_partition_streams(domain, record.cls)
            else plan(record.cls, element_type)
            for record in records.values()
            for _ in record.cls.meta_.stream_categories
        ]
    return planned


def _reads_partition_streams(domain: Domain, handler_cls: type[Any]) -> bool:
    """Return whether the engine gives the handler one partitioned stream subscription.

    The inline broker ignores ``sequential_by``. ``init()`` refuses any other
    broker that cannot partition streams.
    """
    if handler_cls.element_type != DomainObjects.PROCESS_MANAGER:
        return False
    broker = domain.config.get("brokers", {}).get("default", {})
    return (
        bool(handler_cls.meta_.sequential_by)
        and broker.get("provider", "inline") != "inline"
    )


def _partitioned(pm_cls: type[Any]) -> PlannedSubscription:
    return PlannedSubscription(
        pm_cls.__name__,
        DomainObjects.PROCESS_MANAGER,
        SubscriptionType.STREAM,
        "the handler's `sequential_by`",
        needs_stream=True,
    )


def command_subscription(domain: Domain, stream_category: str) -> PlannedSubscription:
    """Return the one subscription the engine builds on a command stream category.

    The first handler registered for the category gives the subscription its
    settings. With no handler in this domain, the server configuration decides,
    because the handler runs in another process. ``handler_name`` is then empty.

    Raises:
        ConfigurationError: The handler or ``[server]`` names an unknown profile,
            or ``[server.profiles]`` is invalid.
    """
    handler_cls = next(
        (
            record.cls
            for record in domain.registry.command_handlers.values()
            if record.cls.meta_.stream_category == stream_category
        ),
        None,
    )
    return PlannedSubscription(
        handler_cls.__name__ if handler_cls else "",
        DomainObjects.COMMAND_HANDLER,
        # The engine subscribes a dispatcher, and the settings under
        # ``server.subscriptions`` are looked up by the subscriber's name.
        *ConfigResolver(domain).subscription_type_choice(
            command_dispatcher_name(stream_category),
            handler_cls.meta_ if handler_cls else None,
        ),
    )

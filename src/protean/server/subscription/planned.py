"""List the subscriptions an engine would build for a domain, without an engine."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.factory import broker_supports_partitioning
from protean.server.subscription.profiles import SubscriptionType
from protean.utils import DomainObjects
from protean.utils.dlq import command_dispatcher_name

if TYPE_CHECKING:
    from protean.domain import Domain


class PlannedSubscription(NamedTuple):
    """One subscription the engine would build for a handler."""

    handler_name: str
    element_type: DomainObjects
    subscription_type: SubscriptionType | None
    """``None`` when the type depends on a broker that is not connected yet."""
    source: str
    """The setting that chose the subscription type."""
    type_location: str | None
    """Where a ``subscription_type`` takes effect, such as "on `OrderMailer`".

    ``None`` when the handler can ignore that setting.
    """


def _type_location(handler_cls: type[Any]) -> str:
    # ``subscription_config`` hides the ``subscription_type`` option, even with a
    # ``None`` value.
    options = getattr(handler_cls.meta_, "subscription_config", None) or {}
    if "subscription_type" in options:
        return f"in the `subscription_config` of `{handler_cls.__name__}`"
    return f"on `{handler_cls.__name__}`"


def planned_subscriptions(
    domain: Domain, *, brokers_connected: bool = True
) -> list[PlannedSubscription]:
    """Return the subscriptions the engine would build for the domain's handlers.

    Broker subscribers are left out. Call it once the handlers have their stream
    categories.

    Args:
        domain: The domain whose handlers to list.
        brokers_connected: Whether the domain's brokers are initialized. Without
            them, the ``subscription_type`` of a ``sequential_by`` process
            manager is ``None`` unless its options or the server configuration
            choose a stream subscription.

    Raises:
        ConfigurationError: A handler or the server configuration names an unknown
            profile, or ``[server.profiles]`` is invalid. Also when
            ``[server.subscriptions]``, or a handler's section in it, is not a
            table.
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
            _type_location(handler_cls),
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
    for record in registry.command_handlers.values():
        # Only the first handler of a category decides its subscription. The
        # multi-worker guard resolves every handler, so each profile must exist.
        plan(record.cls, DomainObjects.COMMAND_HANDLER)
    planned += [
        plan(record.cls, DomainObjects.PROJECTOR)
        for record in registry.projectors.values()
        for _ in record.cls.meta_.stream_categories
    ]
    partitions = broker_supports_partitioning(domain) if brokers_connected else None
    for record in registry.process_managers.values():
        subscription = plan(record.cls, DomainObjects.PROCESS_MANAGER)
        per_category = [subscription for _ in record.cls.meta_.stream_categories]
        if record.cls.meta_.sequential_by and per_category and partitions is not False:
            # One partitioned subscription covers every category.
            per_category = [_sequential(subscription, partitions)]
        planned += per_category
    return planned


def _sequential(
    subscription: PlannedSubscription, partitions: bool | None
) -> PlannedSubscription:
    """Return the plan of a ``sequential_by`` process manager.

    On a broker that partitions streams, the engine always reads partition
    streams for it. ``partitions`` is ``None`` when the broker is not connected.
    """
    if partitions:
        subscription = subscription._replace(
            subscription_type=SubscriptionType.STREAM,
            source="the handler's `sequential_by`",
        )
    elif subscription.subscription_type != SubscriptionType.STREAM:
        subscription = subscription._replace(subscription_type=None)
    return subscription._replace(type_location=None)


def command_subscription(domain: Domain, stream_category: str) -> PlannedSubscription:
    """Return the one subscription the engine builds on a command stream category.

    The first handler registered for the category gives the subscription its
    settings. With no handler in this domain, the server configuration decides,
    because the handler runs in another process. ``handler_name`` is then empty.

    Raises:
        ConfigurationError: The handler or the server configuration names an
            unknown profile, or ``[server.profiles]`` is invalid. Also when
            ``[server.subscriptions]``, or the category's section in it, is not a
            table.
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
        _type_location(handler_cls)
        if handler_cls
        else f'under `[server.subscriptions."{command_dispatcher_name(stream_category)}"]`',
    )

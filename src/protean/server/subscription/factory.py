"""Build the subscription that a handler's resolved configuration selects."""

import logging
from typing import TYPE_CHECKING, Protocol, Union, cast

from protean.port.broker import BrokerCapabilities
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.server.subscription.partitioned_stream_subscription import (
    PartitionedStreamSubscription,
)
from protean.server.subscription.profiles import SubscriptionConfig, SubscriptionType
from protean.server.subscription.stream_subscription import StreamSubscription

if TYPE_CHECKING:
    from protean.core.command import BaseCommand
    from protean.core.command_handler import BaseCommandHandler
    from protean.core.event import BaseEvent
    from protean.core.event_handler import BaseEventHandler
    from protean.core.process_manager import BaseProcessManager
    from protean.domain import Domain
    from protean.server import Engine
    from protean.utils.container import Options
    from protean.utils.eventing import Message
    from protean.utils.mixins import HandlerMixin

    from . import BaseSubscription


class CommandDispatcherProtocol(Protocol):
    """Structural type for the engine's ``CommandDispatcher``.

    The engine may pass a ``CommandDispatcher`` *instance* in place of a handler
    class to :meth:`SubscriptionFactory.create_subscription` when several command
    handlers share a stream category. The factory and the subscriptions use the
    handler duck-typed. The Protocol declares only the parts they read.
    """

    __name__: str
    __module__: str
    __qualname__: str
    meta_: "Options"

    def resolve_handler(
        self, message: "Message | BaseCommand | BaseEvent"
    ) -> "type[BaseCommandHandler] | None": ...

    def _handle(
        self, message: "Message | BaseCommand | BaseEvent"
    ) -> object | None: ...

    def handle_error(self, exc: Exception, message: "Message") -> None: ...


logger = logging.getLogger(__name__)


def broker_supports_partitioning(domain: "Domain") -> bool:
    """Return True when the domain's default broker advertises ``STREAM_PARTITIONING``.

    The factory calls it to decide whether a category is physically partitioned. The
    engine calls it to decide whether a ``sequential_by`` process manager gets a
    single subscription across its categories. Both callers then make the same
    partitioning decision (ADR-0028 decision 8). Under a broker without
    partitioning, such as the inline broker, ``sequential_by`` has no effect and
    neither path partitions.
    """
    broker = domain.brokers.get("default")
    return (
        broker is not None
        and BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities
    )


# A handler class, or a duck-typed ``CommandDispatcher`` instance that routes several
# command handlers on one stream. Event handlers, command handlers, projectors and
# process managers are all ``HandlerMixin`` subclasses.
HandlerArg = Union[
    "type[HandlerMixin]",
    "CommandDispatcherProtocol",
]


class SubscriptionFactory:
    """Create subscriptions of the type each handler's configuration selects.

    ``ConfigResolver`` picks the subscription type and settings from the handler's
    Meta options, the server configuration and the profile defaults.

    Args:
        engine: The engine that runs the subscriptions.
    """

    def __init__(self, engine: "Engine") -> None:
        self._engine = engine
        self._config_resolver = ConfigResolver(engine.domain)

    @property
    def engine(self) -> "Engine":
        """Get the engine instance."""
        return self._engine

    @property
    def config_resolver(self) -> ConfigResolver:
        """Get the ConfigResolver instance."""
        return self._config_resolver

    def create_subscription(
        self,
        handler: "HandlerArg",
        stream_category: str,
    ) -> "BaseSubscription":
        """Create the subscription that the handler's resolved configuration names.

        The configuration comes from ``ConfigResolver.resolve``.

        Args:
            handler: The event or command handler class, or a command dispatcher.
            stream_category: The stream category to subscribe to.

        Returns:
            A ``StreamSubscription``, a ``PartitionedStreamSubscription`` when the
            stream category is partitioned, or an ``EventStoreSubscription``.

        Raises:
            ConfigurationError: If the configuration is invalid.

        Example:
            >>> subscription = factory.create_subscription(
            ...     handler=OrderEventHandler,
            ...     stream_category="orders"
            ... )
        """
        handler_name = handler.__name__

        logger.debug(
            "Creating subscription for handler '%s' on stream category '%s'",
            handler_name,
            stream_category,
        )

        config = self._config_resolver.resolve(handler, stream_category=stream_category)

        self._log_subscription_creation(handler_name, stream_category, config)

        subscription = self._create_subscription_from_config(
            handler=handler,
            stream_category=stream_category,
            config=config,
        )

        logger.debug(
            "Created %s for handler '%s' on stream '%s'",
            subscription.__class__.__name__,
            handler_name,
            stream_category,
        )

        return subscription

    def _create_subscription_from_config(
        self,
        handler: "HandlerArg",
        stream_category: str,
        config: SubscriptionConfig,
    ) -> "BaseSubscription":
        # ``from_config`` declares the narrower handler-class type. At run time it also
        # accepts the engine's ``CommandDispatcher`` instance. It reads only
        # ``__name__``, ``__module__``, ``__qualname__`` and the routing methods.
        handler_arg = cast("type[BaseEventHandler | BaseCommandHandler]", handler)

        if config.subscription_type == SubscriptionType.STREAM:
            if self._is_partitioned_category(stream_category):
                # Every handler on a partitioned category consumes from
                # ``{category}:{key}`` partition streams (its events are
                # published there, not to the base stream), so it needs the
                # partitioned consumer even if it did not itself declare
                # ``sequential_by`` (ADR-0028).
                return PartitionedStreamSubscription.from_partitioned_config(
                    engine=self._engine,
                    stream_category=stream_category,
                    handler=handler_arg,
                    config=config,
                    stream_categories=[stream_category],
                    correlated=False,
                )
            return StreamSubscription.from_config(
                engine=self._engine,
                stream_category=stream_category,
                handler=handler_arg,
                config=config,
            )
        else:  # EVENT_STORE
            return EventStoreSubscription.from_config(
                engine=self._engine,
                stream_category=stream_category,
                handler=handler_arg,
                config=config,
            )

    def _is_partitioned_category(self, stream_category: str) -> bool:
        """Return True when events on the stream category are physically partitioned.

        A category is partitioned only when two conditions hold. Some handler declares
        ``sequential_by`` on it, which puts it in ``domain._partition_keys``. The
        default broker advertises ``STREAM_PARTITIONING``. Under a broker without
        partitioning, the publisher does not split streams, so the consumer stays on the
        base stream with a regular subscription (ADR-0028 decision 8).
        """
        domain = self._engine.domain
        if stream_category not in getattr(domain, "_partition_keys", {}):
            return False
        return broker_supports_partitioning(domain)

    def create_partitioned_pm_subscription(
        self, pm_cls: "type[BaseProcessManager]"
    ) -> "BaseSubscription":
        """Build one partitioned subscription that spans a process manager's categories.

        A ``sequential_by`` process manager leases by correlation value across all
        the categories it subscribes to (ADR-0028 decision 2). One subscription must
        therefore own a correlation value's partition streams in every category at
        once.
        """
        categories = list(pm_cls.meta_.stream_categories)
        primary = categories[0]
        config = self._config_resolver.resolve(pm_cls, stream_category=primary)
        handler_arg = cast("type[BaseEventHandler | BaseCommandHandler]", pm_cls)
        return PartitionedStreamSubscription.from_partitioned_config(
            engine=self._engine,
            stream_category=primary,
            handler=handler_arg,
            config=config,
            stream_categories=categories,
            correlated=True,
        )

    def _log_subscription_creation(
        self,
        handler_name: str,
        stream_category: str,
        config: SubscriptionConfig,
    ) -> None:
        subscription_type_name = config.subscription_type.value.upper()

        if config.subscription_type == SubscriptionType.STREAM:
            logger.debug(
                "Subscription configuration for '%s': "
                "type=%s, messages_per_tick=%d, blocking_timeout_ms=%d, "
                "max_retries=%d, enable_dlq=%s",
                handler_name,
                subscription_type_name,
                config.messages_per_tick,
                config.blocking_timeout_ms,
                config.max_retries,
                config.enable_dlq,
            )
        else:  # EVENT_STORE
            logger.debug(
                "Subscription configuration for '%s': "
                "type=%s, messages_per_tick=%d, position_update_interval=%d, "
                "origin_stream=%s",
                handler_name,
                subscription_type_name,
                config.messages_per_tick,
                config.position_update_interval,
                config.origin_stream,
            )


__all__ = ["SubscriptionFactory"]

"""Resolve subscription settings from class keywords, server config and profiles."""

import logging
import os
from typing import TYPE_CHECKING, Any

from protean.exceptions import ConfigurationError
from protean.server.subscription.profiles import (
    DEFAULT_CONFIG,
    SUBSCRIPTION_CONFIG_FIELDS,
    SubscriptionConfig,
    SubscriptionProfile,
    SubscriptionType,
    build_profile_registry,
)

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.server.subscription.factory import CommandDispatcherProtocol
    from protean.utils.mixins import HandlerMixin

logger = logging.getLogger(__name__)


class ConfigResolver:
    """Merge subscription settings from every configuration level by priority.

    Args:
        domain: The domain whose configuration holds the server settings.
    """

    def __init__(self, domain: "Domain") -> None:
        self._domain = domain
        self._registry_cache: dict[str, dict[str, Any]] | None = None

    @property
    def server_config(self) -> dict[str, Any]:
        """Get the server configuration from the domain."""
        server: dict[str, Any] = self._domain.config.get("server", {})
        return server

    @property
    def profile_registry(self) -> dict[str, dict[str, Any]]:
        """Merged profile registry (built-ins plus custom `[server.profiles]`).

        Built once per resolver and cached. Building validates every custom
        profile section, so an invalid `[server.profiles.<name>]` raises
        `ConfigurationError` on first access.
        """
        if self._registry_cache is None:
            self._registry_cache = build_profile_registry(
                self.server_config.get("profiles", {})
            )
        return self._registry_cache

    def _profile_defaults(self, profile: str | SubscriptionProfile) -> dict[str, Any]:
        """Return a built-in or custom profile's defaults, ignoring case in the name.

        Raises:
            ConfigurationError: If the name is neither a built-in nor a defined
                custom profile.
        """
        name = (
            profile.value
            if isinstance(profile, SubscriptionProfile)
            else str(profile).lower()
        )
        registry = self.profile_registry
        if name not in registry:
            valid = ", ".join(sorted(registry))
            raise ConfigurationError(
                f"Unknown subscription profile '{profile}'. Valid profiles: {valid}"
            )
        return registry[name]

    def resolve(
        self,
        handler_cls: 'type["HandlerMixin"] | "CommandDispatcherProtocol"',
        *,
        stream_category: str | None = None,
    ) -> SubscriptionConfig:
        """Resolve the final subscription configuration for a handler.

        A setting at a higher level overrides the same setting at a lower level.
        From highest to lowest priority:

        1. Handler class keyword ``subscription_config``
        2. Handler class keyword ``subscription_type``
        3. Handler class keyword ``subscription_profile``
        4. Server-level handler-specific config (``server.subscriptions.HandlerName``)
        5. Server-level defaults (``default_subscription_type``,
           ``messages_per_tick``, ``tick_interval``, the ``stream_subscription``
           settings and ``event_store_subscription.position_update_interval``, all
           under ``server``)
        6. The profile that ``server.default_subscription_profile`` names, used only
           when no higher level names a profile
        7. Hardcoded defaults

        A ``profile`` in ``subscription_config`` replaces ``subscription_profile`` and
        applies at level 3, below ``subscription_type``. A ``profile`` in the
        handler-specific config applies at level 4, below the other settings there. It
        is ignored when the handler class names a profile. The ``source_stream`` class
        keyword overrides an ``origin_stream`` from any level.

        Args:
            handler_cls: The handler class to resolve configuration for.
            stream_category: Optional stream category override.

        Example:
            >>> config = resolver.resolve(OrderEventHandler)
            >>> config.subscription_type
            <SubscriptionType.STREAM: 'stream'>
        """
        handler_name = handler_cls.__name__

        logger.debug(
            "Resolving subscription configuration for handler '%s'", handler_name
        )

        # Build (and validate) the profile registry up front so an invalid
        # [server.profiles] section fails fast, even if this handler names no
        # profile.
        _ = self.profile_registry

        server_defaults = self._get_server_defaults()
        handler_server_config = self._get_handler_server_config(handler_name)
        handler_meta_config = self._get_handler_meta_config(handler_cls)

        server_default_profile = (
            server_defaults.pop("profile", None) if server_defaults else None
        )
        handler_server_profile = (
            handler_server_config.pop("profile", None)
            if handler_server_config
            else None
        )
        handler_meta_profile = (
            handler_meta_config.pop("profile", None) if handler_meta_config else None
        )

        # Priority 7: hardcoded defaults.
        resolved: dict[str, Any] = dict(DEFAULT_CONFIG)
        logger.debug("Starting with hardcoded defaults: %s", resolved)

        # Priority 6: the server default profile, only when no higher level names a
        # profile.
        if (
            server_default_profile
            and not handler_server_profile
            and not handler_meta_profile
        ):
            profile_defaults = self._profile_defaults(server_default_profile)
            resolved = self._merge_configs(resolved, profile_defaults)
            logger.debug(
                "After applying server default profile '%s': %s",
                server_default_profile,
                resolved,
            )

        # Priority 5: Apply server-level defaults
        if server_defaults:
            resolved = self._merge_configs(resolved, server_defaults)
            logger.debug("After applying server defaults: %s", resolved)

        # Priority 4: server-level handler-specific config. Its profile applies first,
        # unless the handler class names a profile.
        if handler_server_profile and not handler_meta_profile:
            profile_defaults = self._profile_defaults(handler_server_profile)
            resolved = self._merge_configs(resolved, profile_defaults)
            logger.debug(
                "After applying handler server profile '%s': %s",
                handler_server_profile,
                resolved,
            )

        if handler_server_config:
            resolved = self._merge_configs(resolved, handler_server_config)
            logger.debug("After applying handler-specific server config: %s", resolved)

        # Priority 3: the profile the handler class names. It overrides server config.
        if handler_meta_profile:
            profile_defaults = self._profile_defaults(handler_meta_profile)
            resolved = self._merge_configs(resolved, profile_defaults)
            logger.debug(
                "After applying handler class keyword profile '%s': %s",
                handler_meta_profile,
                resolved,
            )

        # Priorities 1 and 2: the handler's subscription_config and subscription_type.
        # _get_handler_meta_config has already put subscription_config over
        # subscription_type.
        if handler_meta_config:
            resolved = self._merge_configs(resolved, handler_meta_config)
            logger.debug("After applying handler class keyword config: %s", resolved)

        subscription_type = self._resolve_subscription_type(
            resolved.get("subscription_type", DEFAULT_CONFIG["subscription_type"])
        )
        resolved["subscription_type"] = subscription_type

        self._sanitize_for_subscription_type(resolved)

        if subscription_type == SubscriptionType.EVENT_STORE:
            self._log_event_store_warning(handler_name)

        config = self._create_subscription_config(resolved)

        logger.debug(
            "Final resolved configuration for '%s': %s", handler_name, config.to_dict()
        )

        return config

    def _get_server_defaults(self) -> dict[str, Any]:
        """Collect the subscription defaults from the server configuration."""
        config: dict[str, Any] = {}
        server = self.server_config

        default_type = server.get("default_subscription_type")
        if default_type is not None:
            config["subscription_type"] = default_type

        default_profile = server.get("default_subscription_profile")
        if default_profile is not None:
            config["profile"] = default_profile

        for key in ["messages_per_tick", "tick_interval"]:
            if key in server:
                config[key] = server[key]

        stream_config = server.get("stream_subscription", {})
        for key in [
            "blocking_timeout_ms",
            "max_retries",
            "retry_delay_seconds",
            "enable_dlq",
            "circuit_breaker_threshold",
            "circuit_breaker_reset_seconds",
        ]:
            if key in stream_config:
                config[key] = stream_config[key]

        event_store_config = server.get("event_store_subscription", {})
        for key in ["position_update_interval"]:
            if key in event_store_config:
                config[key] = event_store_config[key]

        return config

    def _get_handler_server_config(self, handler_name: str) -> dict[str, Any]:
        subscriptions = self.server_config.get("subscriptions", {})
        return dict(subscriptions.get(handler_name, {}))

    def _get_handler_meta_config(
        self, handler_cls: 'type["HandlerMixin"] | "CommandDispatcherProtocol"'
    ) -> dict[str, Any]:
        """Collect the subscription settings from the handler's ``meta_`` options."""
        config: dict[str, Any] = {}

        meta = getattr(handler_cls, "meta_", None)
        if meta is None:
            return config

        subscription_type = getattr(meta, "subscription_type", None)
        if subscription_type is not None:
            config["subscription_type"] = subscription_type

        subscription_profile = getattr(meta, "subscription_profile", None)
        if subscription_profile is not None:
            config["profile"] = subscription_profile

        subscription_config = getattr(meta, "subscription_config", None)
        if subscription_config:
            config.update(subscription_config)

        stream_category = getattr(meta, "stream_category", None)
        if stream_category is not None:
            config["stream_category"] = stream_category

        source_stream = getattr(meta, "source_stream", None)
        if source_stream is not None:
            config["origin_stream"] = source_stream

        return config

    def _merge_configs(
        self, base: dict[str, Any], override: dict[str, Any]
    ) -> dict[str, Any]:
        result = dict(base)
        result.update(
            {key: value for key, value in override.items() if value is not None}
        )
        return result

    def _resolve_subscription_type(
        self, sub_type: str | SubscriptionType
    ) -> SubscriptionType:
        """Return the subscription type for a value, or EVENT_STORE if it is unknown."""
        if isinstance(sub_type, SubscriptionType):
            return sub_type

        if isinstance(sub_type, str):
            try:
                return SubscriptionType(sub_type.lower())
            except ValueError:
                logger.warning(
                    "Unknown subscription type '%s', defaulting to EVENT_STORE",
                    sub_type,
                )
                return SubscriptionType.EVENT_STORE

        return SubscriptionType.EVENT_STORE

    def _sanitize_for_subscription_type(self, resolved: dict[str, Any]) -> None:
        """Change in place the settings the resolved subscription type cannot use."""
        subscription_type = resolved.get("subscription_type")

        # EVENT_STORE does not support DLQ
        if subscription_type == SubscriptionType.EVENT_STORE and resolved.get(
            "enable_dlq"
        ):
            resolved["enable_dlq"] = False
            logger.debug("Disabled enable_dlq for EVENT_STORE subscription type")

    def _log_event_store_warning(self, handler_name: str) -> None:
        if self._is_production_environment():
            logger.warning(
                "Handler '%s' is using EventStoreSubscription in production. "
                "For production workloads, consider using StreamSubscription which provides: "
                "transactional outbox pattern, automatic retry mechanisms, "
                "dead letter queue, and horizontal scaling with consumer groups.",
                handler_name,
            )

    @staticmethod
    def _is_production_environment() -> bool:
        env_vars = ["PROTEAN_ENV", "PYTHON_ENV", "ENV", "ENVIRONMENT"]
        production_values = {"production", "prod", "prd"}

        for var in env_vars:
            value = os.environ.get(var, "").lower()
            if value in production_values:
                return True

        return False

    def _create_subscription_config(
        self, resolved: dict[str, Any]
    ) -> SubscriptionConfig:
        # Drop keys that SubscriptionConfig does not accept, such as
        # ``stream_category``.
        config_kwargs = {
            key: value
            for key, value in resolved.items()
            if key in SUBSCRIPTION_CONFIG_FIELDS
        }

        return SubscriptionConfig(**config_kwargs)


__all__ = ["ConfigResolver"]

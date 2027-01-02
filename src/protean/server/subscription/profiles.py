"""Subscription profiles, their defaults, and the subscription configuration."""

import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from enum import Enum
from typing import Any

from protean.exceptions import ConfigurationError

logger = logging.getLogger(__name__)


class SubscriptionType(Enum):
    """The ways a handler can receive messages.

    The subscription types reference page says when to use each.
    """

    STREAM = "stream"
    """Reads from a broker stream through a consumer group, with retries and a
    dead letter queue."""

    EVENT_STORE = "event_store"
    """Reads directly from the event store, with no stream retention. It records
    exhausted positions in a ``failed-*`` stream instead of a broker dead letter
    queue."""


class CircuitBreakerState(Enum):
    """States of a subscription's circuit breaker.

    The breaker counts consecutive handler-outcome failures per subscription.
    It pauses reads while a downstream dependency appears to fail. The server
    hardening reference page describes the full state machine.
    """

    CLOSED = "closed"
    """Reads and processing proceed. Each failure adds one to the counter, and
    each success resets it to zero."""

    OPEN = "open"
    """Reads are paused. Pending messages stay in the stream's pending entries
    list for redelivery. The breaker moves to HALF_OPEN once
    ``circuit_breaker_reset_seconds`` has elapsed."""

    HALF_OPEN = "half_open"
    """A single probe message goes through. A successful probe closes the
    breaker. A failing probe opens it again and restarts the reset timer."""


class SubscriptionProfile(Enum):
    """Built-in sets of subscription defaults.

    ``PROFILE_DEFAULTS`` holds each profile's values. A caller can override any
    single option on top of a profile. The subscription configuration
    reference page lists every profile's values.
    """

    PRODUCTION = "production"
    """A STREAM profile with larger batches and the DLQ on."""

    FAST = "fast"
    """A STREAM profile with small batches and short blocking timeouts."""

    BATCH = "batch"
    """A STREAM profile with the largest batches and the longest blocking
    timeouts."""

    DEBUG = "debug"
    """A STREAM profile with one message per tick and the DLQ off."""

    PROJECTION = "projection"
    """An EVENT_STORE profile for building read models."""


PROFILE_DEFAULTS: dict[SubscriptionProfile, dict[str, Any]] = {
    SubscriptionProfile.PRODUCTION: {
        "subscription_type": SubscriptionType.STREAM,
        "messages_per_tick": 100,
        "tick_interval": 0,
        "blocking_timeout_ms": 5000,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": True,
        "position_update_interval": 10,
        "origin_stream": None,
        "circuit_breaker_threshold": 10,
        "circuit_breaker_reset_seconds": 60,
    },
    SubscriptionProfile.FAST: {
        "subscription_type": SubscriptionType.STREAM,
        "messages_per_tick": 10,
        "tick_interval": 0,
        "blocking_timeout_ms": 100,
        "max_retries": 2,
        "retry_delay_seconds": 0,
        "enable_dlq": True,
        "position_update_interval": 5,
        "origin_stream": None,
        "circuit_breaker_threshold": 10,
        "circuit_breaker_reset_seconds": 60,
    },
    SubscriptionProfile.BATCH: {
        "subscription_type": SubscriptionType.STREAM,
        "messages_per_tick": 500,
        "tick_interval": 0,
        "blocking_timeout_ms": 10000,
        "max_retries": 5,
        "retry_delay_seconds": 2,
        "enable_dlq": True,
        "position_update_interval": 50,
        "origin_stream": None,
        "circuit_breaker_threshold": 10,
        "circuit_breaker_reset_seconds": 60,
    },
    SubscriptionProfile.DEBUG: {
        "subscription_type": SubscriptionType.STREAM,
        "messages_per_tick": 1,
        "tick_interval": 1,
        "blocking_timeout_ms": 1000,
        "max_retries": 1,
        "retry_delay_seconds": 0,
        "enable_dlq": False,
        "position_update_interval": 1,
        "origin_stream": None,
        "circuit_breaker_threshold": 10,
        "circuit_breaker_reset_seconds": 60,
    },
    SubscriptionProfile.PROJECTION: {
        "subscription_type": SubscriptionType.EVENT_STORE,
        "messages_per_tick": 100,
        "tick_interval": 0,
        # EVENT_STORE ignores the stream options. ``from_profile`` reads every
        # key from the profile, so each profile sets them all.
        "blocking_timeout_ms": 5000,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": False,  # Validation rejects a DLQ on EVENT_STORE.
        "position_update_interval": 10,
        "origin_stream": None,
        "circuit_breaker_threshold": 10,
        "circuit_breaker_reset_seconds": 60,
    },
}

# Shared with StreamSubscription, which checks the same value when it is built
# without a SubscriptionConfig.
_BLOCKING_TIMEOUT_ERROR = (
    "blocking_timeout_ms must be positive. A value of 0 would make the poll "
    "loop query the broker with no pause"
)

# Defaults when no profile is given. STREAM is the default type. Its blocking
# reads set the pace, so ``tick_interval`` is 0 and no sleep runs between ticks.
DEFAULT_CONFIG: dict[str, Any] = {
    "subscription_type": SubscriptionType.STREAM,
    "messages_per_tick": 10,
    "tick_interval": 0,
    "blocking_timeout_ms": 5000,
    "max_retries": 3,
    "retry_delay_seconds": 1,
    "enable_dlq": True,
    "position_update_interval": 10,
    "origin_stream": None,
    "circuit_breaker_threshold": 10,
    "circuit_breaker_reset_seconds": 60,
}

# Lowercase built-in profile names, which a custom profile may not reuse.
BUILTIN_PROFILE_NAMES: frozenset[str] = frozenset(p.value for p in SubscriptionProfile)

# The fields a custom profile may set. The two DLQ overrides are set per handler,
# so ``DEFAULT_CONFIG`` leaves them out. ``inherits`` selects the base profile, and
# the resolver reads it apart from the config fields.
PROFILE_FIELDS: frozenset[str] = frozenset(DEFAULT_CONFIG)


def build_profile_registry(
    custom_profiles: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return every profile's resolved defaults, keyed by lowercase profile name.

    The registry holds the built-in profiles, keyed by their ``.value`` names,
    and the custom profiles from the ``[server.profiles.<name>]`` sections of
    ``domain.toml``. Custom names are lowercased.

    A custom profile is a dict of subscription config overrides. It may set
    ``inherits = "<built-in>"`` to base its defaults on a built-in profile.
    Without ``inherits``, the base is :data:`DEFAULT_CONFIG`. An override set
    to ``None`` keeps the base value. Built-in entries are fresh copies, so
    callers never mutate :data:`PROFILE_DEFAULTS`.

    Args:
        custom_profiles: The raw ``[server.profiles]`` mapping of profile name to
            config dict. ``None`` or an empty mapping yields only the built-ins.

    Raises:
        ConfigurationError: A custom profile reuses a built-in name, sets an
            unknown field, or inherits from anything other than a built-in.
            Also raised when ``[server.profiles]``, a profile name, a profile
            section or a field name has the wrong type.
    """
    registry: dict[str, dict[str, Any]] = {
        profile.value: dict(defaults) for profile, defaults in PROFILE_DEFAULTS.items()
    }

    if custom_profiles is None:
        return registry

    # The type check runs before the emptiness check. A truthiness test first
    # would return early for ``profiles = false``, ``0`` or ``""``. It would accept
    # such a mistyped scalar unnoticed, and still reject ``profiles = "x"``.
    # Without the type check, a mistyped scalar fails on ``.items()`` with a raw
    # AttributeError, or goes unnoticed.
    if not isinstance(custom_profiles, Mapping):
        raise ConfigurationError(
            f"[server.profiles] must be a table of named profile sections, got "
            f"{type(custom_profiles).__name__}."
        )

    if not custom_profiles:
        return registry

    for raw_name, raw_config in custom_profiles.items():
        name, defaults = _resolve_custom_profile(registry, raw_name, raw_config)
        registry[name] = defaults

    return registry


def _resolve_custom_profile(
    registry: dict[str, dict[str, Any]], raw_name: Any, raw_config: Any
) -> tuple[str, dict[str, Any]]:
    """Return the lowercase name and resolved defaults of one custom profile.

    Raises:
        ConfigurationError: If the name is not a string or shadows a built-in,
            the section is not a table, or ``inherits`` or a field is invalid.
    """
    # TOML keys are always strings, but a config built in code can use another
    # key type.
    if not isinstance(raw_name, str):
        raise ConfigurationError(
            f"Custom subscription profile names must be strings, got "
            f"{type(raw_name).__name__} ({raw_name!r})."
        )
    name = raw_name.lower()

    if name in BUILTIN_PROFILE_NAMES:
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' shadows a built-in "
            f"profile name. Built-in names are reserved: "
            f"{', '.join(sorted(BUILTIN_PROFILE_NAMES))}."
        )

    if not isinstance(raw_config, dict):
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' must be a table of "
            f"config overrides, got {type(raw_config).__name__}."
        )

    overrides = dict(raw_config)
    inherits = overrides.pop("inherits", None)
    base = _custom_profile_base(registry, raw_name, inherits)
    _check_custom_profile_fields(raw_name, overrides)

    # A None override keeps the inherited or default value. The resolver's
    # ``_merge_configs`` treats None the same way. If this step applied the None,
    # ``_merge_configs`` would later drop it and the field would revert to the
    # hardcoded default.
    base.update({key: value for key, value in overrides.items() if value is not None})
    return name, base


def _custom_profile_base(
    registry: dict[str, dict[str, Any]], raw_name: str, inherits: Any
) -> dict[str, Any]:
    """Return a copy of the defaults of the built-in profile that ``inherits`` names.

    Returns a copy of :data:`DEFAULT_CONFIG` when ``inherits`` is ``None``.
    """
    # Inheritance is one level, onto a built-in base. A custom name or the
    # profile's own name is not a built-in. This rule therefore also rejects the
    # only cycles a config can form. One is a profile that inherits itself, and
    # the other is a custom profile that inherits another custom profile.
    if inherits is None:
        return dict(DEFAULT_CONFIG)

    # A non-string value, such as a TOML array or inline table, is not a name.
    # Rejecting it here keeps an unhashable value out of the membership test.
    if not isinstance(inherits, str):
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' has a non-string "
            f"'inherits' value ({inherits!r}). 'inherits' must name a "
            f"built-in profile: "
            f"{', '.join(sorted(BUILTIN_PROFILE_NAMES))}."
        )
    inherits_name = inherits.lower()
    if inherits_name not in BUILTIN_PROFILE_NAMES:
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' inherits from "
            f"'{inherits}', which is not a built-in profile. Inheritance "
            f"is a single level onto a built-in base: "
            f"{', '.join(sorted(BUILTIN_PROFILE_NAMES))}."
        )
    return dict(registry[inherits_name])


def _check_custom_profile_fields(raw_name: str, overrides: dict[Any, Any]) -> None:
    """Raise ``ConfigurationError`` for a non-string or unknown field name."""
    # TOML field names are always strings, but a config built in code can use
    # another key type. The unknown-field check below sorts and joins the names.
    # A mix of strings and other types would raise a raw TypeError there, in
    # place of a ConfigurationError.
    non_string_fields = [key for key in overrides if not isinstance(key, str)]
    if non_string_fields:
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' has non-string "
            f"field name(s): {non_string_fields!r}. Field names must be "
            "strings."
        )

    unknown = set(overrides) - PROFILE_FIELDS
    if unknown:
        raise ConfigurationError(
            f"Custom subscription profile '{raw_name}' has unknown "
            f"field(s): {', '.join(sorted(unknown))}. Allowed fields: "
            f"{', '.join(sorted(PROFILE_FIELDS))}."
        )


@dataclass
class SubscriptionConfig:
    """Options of a StreamSubscription or an EventStoreSubscription.

    Construction calls :meth:`validate`. It raises ``ConfigurationError`` for an
    out-of-range value, and for ``enable_dlq`` on an EVENT_STORE subscription.
    The subscription configuration reference page describes each option.

    Example:
        >>> config = SubscriptionConfig.from_profile(SubscriptionProfile.PRODUCTION)
        >>> config.messages_per_tick
        100

        >>> config = SubscriptionConfig.from_dict({
        ...     "profile": "fast",
        ...     "enable_dlq": False
        ... })
        >>> config.subscription_type
        <SubscriptionType.STREAM: 'stream'>
    """

    subscription_type: SubscriptionType = field(
        default_factory=lambda: DEFAULT_CONFIG["subscription_type"]
    )
    messages_per_tick: int = field(
        default_factory=lambda: DEFAULT_CONFIG["messages_per_tick"]
    )
    tick_interval: int = field(default_factory=lambda: DEFAULT_CONFIG["tick_interval"])
    """Seconds between processing ticks."""

    blocking_timeout_ms: int = field(
        default_factory=lambda: DEFAULT_CONFIG["blocking_timeout_ms"]
    )
    """Longest wait of an idle blocking read, in milliseconds, for STREAM only.
    Must be positive."""

    max_retries: int = field(default_factory=lambda: DEFAULT_CONFIG["max_retries"])
    """Attempts in total before a message moves to the DLQ, the first included, for
    STREAM only."""

    retry_delay_seconds: float = field(
        default_factory=lambda: DEFAULT_CONFIG["retry_delay_seconds"]
    )
    """Delay between retries in seconds, for STREAM only."""

    enable_dlq: bool = field(default_factory=lambda: DEFAULT_CONFIG["enable_dlq"])
    """Whether the dead letter queue is on, for STREAM only."""

    position_update_interval: int = field(
        default_factory=lambda: DEFAULT_CONFIG["position_update_interval"]
    )
    """How often the position is persisted, for EVENT_STORE only."""

    origin_stream: str | None = None
    """Filter on the origin stream name."""

    dlq_retention_hours: int | None = None
    """Override of ``[server.dlq] retention_hours`` for this subscription. None
    inherits the global value. Must be positive when set."""

    dlq_alert_threshold: int | None = None
    """Override of ``[server.dlq] alert_threshold`` for this subscription. None
    inherits the global value. Must be positive when set."""

    circuit_breaker_threshold: int = field(
        default_factory=lambda: DEFAULT_CONFIG["circuit_breaker_threshold"]
    )
    """Consecutive handler failures that trip the circuit breaker OPEN, for
    STREAM only."""

    circuit_breaker_reset_seconds: float = field(
        default_factory=lambda: DEFAULT_CONFIG["circuit_breaker_reset_seconds"]
    )
    """Seconds an OPEN breaker waits before it allows a single HALF_OPEN probe,
    for STREAM only. Must be positive and finite."""

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Check every option, and warn about an EVENT_STORE subscription in production.

        Raises:
            ConfigurationError: An option is out of range, or ``enable_dlq`` is
                set on an EVENT_STORE subscription.
        """
        errors = (
            _numeric_option_errors(self)
            + _dlq_override_errors(self)
            + _event_store_option_errors(self)
        )

        if self.subscription_type == SubscriptionType.EVENT_STORE:
            self._log_event_store_warning()

        if errors:
            raise ConfigurationError(
                f"Invalid subscription configuration: {'; '.join(errors)}"
            )

    def _log_event_store_warning(self) -> None:
        if self._is_production_environment():
            logger.warning(
                "⚠️ EventStoreSubscription is being used in production. "
                "For production workloads, consider using StreamSubscription which provides: "
                "transactional outbox pattern, automatic retry mechanisms, "
                "dead letter queue, and horizontal scaling with consumer groups."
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

    @classmethod
    def from_profile(
        cls,
        profile: SubscriptionProfile,
        *,
        subscription_type: SubscriptionType | None = None,
        messages_per_tick: int | None = None,
        tick_interval: int | None = None,
        blocking_timeout_ms: int | None = None,
        max_retries: int | None = None,
        retry_delay_seconds: float | None = None,
        enable_dlq: bool | None = None,
        position_update_interval: int | None = None,
        origin_stream: str | None = None,
        dlq_retention_hours: int | None = None,
        dlq_alert_threshold: int | None = None,
        circuit_breaker_threshold: int | None = None,
        circuit_breaker_reset_seconds: float | None = None,
    ) -> "SubscriptionConfig":
        """Create a configuration from a built-in profile, with keyword overrides.

        An override left as ``None`` takes the profile's value. A
        ``dlq_retention_hours`` or ``dlq_alert_threshold`` left as ``None``
        inherits the global ``[server.dlq]`` value.

        Raises:
            ConfigurationError: ``profile`` is not a built-in profile, or the
                resulting configuration fails validation.

        Example:
            >>> config = SubscriptionConfig.from_profile(
            ...     SubscriptionProfile.PRODUCTION,
            ...     messages_per_tick=50
            ... )
            >>> config.messages_per_tick
            50
            >>> config.max_retries
            3
        """
        if profile not in PROFILE_DEFAULTS:
            raise ConfigurationError(f"Unknown subscription profile: {profile}")

        profile_defaults = PROFILE_DEFAULTS[profile]

        overrides: dict[str, Any] = {
            "subscription_type": subscription_type,
            "messages_per_tick": messages_per_tick,
            "tick_interval": tick_interval,
            "blocking_timeout_ms": blocking_timeout_ms,
            "max_retries": max_retries,
            "retry_delay_seconds": retry_delay_seconds,
            "enable_dlq": enable_dlq,
            "position_update_interval": position_update_interval,
            "origin_stream": origin_stream,
            "circuit_breaker_threshold": circuit_breaker_threshold,
            "circuit_breaker_reset_seconds": circuit_breaker_reset_seconds,
        }
        config_kwargs: dict[str, Any] = {
            key: value if value is not None else profile_defaults[key]
            for key, value in overrides.items()
        }
        if dlq_retention_hours is not None:
            config_kwargs["dlq_retention_hours"] = dlq_retention_hours
        if dlq_alert_threshold is not None:
            config_kwargs["dlq_alert_threshold"] = dlq_alert_threshold

        return cls(**config_kwargs)

    @classmethod
    def from_dict(cls, config_dict: dict[str, Any]) -> "SubscriptionConfig":
        """Create a configuration from a dictionary.

        If the dictionary contains a ``profile`` key, that built-in profile's
        defaults are the base, with the other keys acting as overrides. Without
        it, the base is :data:`DEFAULT_CONFIG`.

        Args:
            config_dict: The ``SubscriptionConfig`` field names as keys, plus an
                optional ``profile``. ``profile`` and ``subscription_type`` may
                be strings (case-insensitive) or enum members. Numeric values
                are converted to the field's int or float type, and
                ``enable_dlq`` is converted with ``bool()``. Other keys are
                ignored. The dictionary is not modified.

        Raises:
            ConfigurationError: The configuration is invalid.

        Example:
            >>> config = SubscriptionConfig.from_dict({
            ...     "profile": "production",
            ...     "messages_per_tick": 50
            ... })
            >>> config.messages_per_tick
            50
        """
        config_dict = dict(config_dict)

        profile_name = config_dict.pop("profile", None)

        if profile_name is not None:
            profile = cls._resolve_profile(profile_name)
            profile_defaults = PROFILE_DEFAULTS[profile]
        else:
            profile_defaults = DEFAULT_CONFIG

        subscription_type = config_dict.pop("subscription_type", None)
        if subscription_type is not None:
            subscription_type = cls._resolve_subscription_type(subscription_type)
        else:
            subscription_type = profile_defaults["subscription_type"]

        config_kwargs: dict[str, Any] = {"subscription_type": subscription_type}

        config_keys = [
            ("messages_per_tick", int),
            ("tick_interval", int),
            ("blocking_timeout_ms", int),
            ("max_retries", int),
            ("retry_delay_seconds", float),
            ("enable_dlq", bool),
            ("position_update_interval", int),
            ("origin_stream", str),
            ("dlq_retention_hours", int),
            ("dlq_alert_threshold", int),
            ("circuit_breaker_threshold", int),
            ("circuit_breaker_reset_seconds", float),
        ]

        for key, expected_type in config_keys:
            if key in config_dict:
                value = config_dict[key]
                if expected_type is int and isinstance(value, (int, float)):
                    value = int(value)
                elif expected_type is float and isinstance(value, (int, float)):
                    value = float(value)
                elif expected_type is bool:
                    value = bool(value)
                config_kwargs[key] = value
            elif key in profile_defaults:
                config_kwargs[key] = profile_defaults[key]

        return cls(**config_kwargs)

    @staticmethod
    def _resolve_profile(profile: str | SubscriptionProfile) -> SubscriptionProfile:
        if isinstance(profile, SubscriptionProfile):
            return profile

        if isinstance(profile, str):
            try:
                return SubscriptionProfile(profile.lower())
            except ValueError as e:
                valid_profiles = ", ".join(p.value for p in SubscriptionProfile)
                raise ConfigurationError(
                    f"Unknown subscription profile: '{profile}'. "
                    f"Valid profiles are: {valid_profiles}"
                ) from e

        raise ConfigurationError(
            f"Profile must be a string or SubscriptionProfile, got {type(profile)}"
        )

    @staticmethod
    def _resolve_subscription_type(
        sub_type: str | SubscriptionType,
    ) -> SubscriptionType:
        if isinstance(sub_type, SubscriptionType):
            return sub_type

        if isinstance(sub_type, str):
            try:
                return SubscriptionType(sub_type.lower())
            except ValueError as e:
                valid_types = ", ".join(t.value for t in SubscriptionType)
                raise ConfigurationError(
                    f"Unknown subscription type: '{sub_type}'. "
                    f"Valid types are: {valid_types}"
                ) from e

        raise ConfigurationError(
            f"Subscription type must be a string or SubscriptionType, "
            f"got {type(sub_type)}"
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the options as a dict, with the subscription type as a string."""
        return {
            "subscription_type": self.subscription_type.value,
            "messages_per_tick": self.messages_per_tick,
            "tick_interval": self.tick_interval,
            "blocking_timeout_ms": self.blocking_timeout_ms,
            "max_retries": self.max_retries,
            "retry_delay_seconds": self.retry_delay_seconds,
            "enable_dlq": self.enable_dlq,
            "position_update_interval": self.position_update_interval,
            "origin_stream": self.origin_stream,
            "dlq_retention_hours": self.dlq_retention_hours,
            "dlq_alert_threshold": self.dlq_alert_threshold,
            "circuit_breaker_threshold": self.circuit_breaker_threshold,
            "circuit_breaker_reset_seconds": self.circuit_breaker_reset_seconds,
        }


# The fields come from the dataclass, so the resolver passes on every option that
# ``SubscriptionConfig`` accepts.
SUBSCRIPTION_CONFIG_FIELDS: frozenset[str] = frozenset(
    f.name for f in fields(SubscriptionConfig)
)

# The keys of a ``[server.subscriptions.<Handler>]`` section and of a handler's
# ``subscription_config``. The resolver replaces ``profile`` with the profile's
# values.
HANDLER_CONFIG_KEYS: frozenset[str] = SUBSCRIPTION_CONFIG_FIELDS | {"profile"}


def _numeric_option_errors(config: SubscriptionConfig) -> list[str]:
    """Return an error for each numeric option outside its allowed range."""
    errors: list[str] = []

    if config.messages_per_tick <= 0:
        errors.append("messages_per_tick must be positive")

    if config.tick_interval < 0:
        errors.append("tick_interval must be non-negative")

    if config.blocking_timeout_ms <= 0:
        errors.append(_BLOCKING_TIMEOUT_ERROR)

    if config.max_retries < 0:
        errors.append("max_retries must be non-negative")

    if config.retry_delay_seconds < 0:
        errors.append("retry_delay_seconds must be non-negative")

    if config.position_update_interval <= 0:
        errors.append("position_update_interval must be positive")

    if config.circuit_breaker_threshold < 1:
        errors.append("circuit_breaker_threshold must be at least 1")

    if config.circuit_breaker_reset_seconds <= 0 or not math.isfinite(
        config.circuit_breaker_reset_seconds
    ):
        # Reject inf and nan too. An inf reset keeps the breaker OPEN forever,
        # because it never reaches HALF_OPEN. A nan passes the ``> 0`` test in
        # the gate and turns off the pause unnoticed.
        errors.append("circuit_breaker_reset_seconds must be positive and finite")

    return errors


def _dlq_override_errors(config: SubscriptionConfig) -> list[str]:
    """Return an error for each DLQ override that is not a positive integer."""
    errors: list[str] = []

    for name in ("dlq_retention_hours", "dlq_alert_threshold"):
        value: Any = getattr(config, name)
        if value is None:
            continue
        # A ``${VAR}`` in domain.toml arrives as a string, and a bool is an int.
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append(f"{name} must be an integer when set, got {value!r}")
        elif value <= 0:
            errors.append(f"{name} must be positive when set")

    return errors


def _event_store_option_errors(config: SubscriptionConfig) -> list[str]:
    """Return an error for each option an ``EVENT_STORE`` subscription rejects."""
    errors: list[str] = []

    if config.subscription_type == SubscriptionType.EVENT_STORE and config.enable_dlq:
        errors.append(
            "enable_dlq is not supported for EVENT_STORE subscription type. "
            "EventStoreSubscription handles messages without DLQ support."
        )

    return errors


__all__ = [
    "BUILTIN_PROFILE_NAMES",
    "DEFAULT_CONFIG",
    "PROFILE_DEFAULTS",
    "PROFILE_FIELDS",
    "CircuitBreakerState",
    "SubscriptionConfig",
    "SubscriptionProfile",
    "SubscriptionType",
    "build_profile_registry",
]

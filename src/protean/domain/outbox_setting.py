"""Read the setting that turns the outbox on, and check it against the handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from protean._deprecation import external_stacklevel, warn_from_registry
from protean.exceptions import ConfigurationError
from protean.utils import DomainObjects, Processing, _checked_flag

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.server.subscription.planned import PlannedSubscription

_WHAT_THE_OUTBOX_DOES = (
    "The outbox writes each event and asynchronous command to an outbox table in "
    "the caller's transaction, and the outbox processor publishes the rows to the "
    "broker that stream subscriptions read."
)
_ENABLED_TRUE = (
    "`[outbox] enabled = true` turns the outbox on. It costs outbox tables, one row per "
    "event, and a running outbox processor."
)


def stated_outbox_setting(config: dict[str, Any]) -> bool | None:
    """Return ``[outbox] enabled``, or ``None`` when it is not set.

    Raises:
        ConfigurationError: ``[outbox]`` is not a table, or ``enabled`` is not a
            boolean or an accepted spelling of one.
    """
    section = config.get("outbox", {})
    if not isinstance(section, dict):
        raise ConfigurationError(f"[outbox] must be a table, got {section!r}")
    value = section.get("enabled")
    return None if value is None else _checked_flag("outbox.enabled", value)


def _deprecated_switches(config: dict[str, Any]) -> dict[str, str]:
    """Return the deprecated settings that ask for the outbox, by registry slug."""
    switches: dict[str, str] = {}
    if config.get("enable_outbox", False) is True:
        switches["enable_outbox_setting"] = "`enable_outbox = true`"
    if config.get("server", {}).get("default_subscription_type") == "stream":
        switches["stream_default_turns_on_outbox"] = (
            "Turning on the outbox through "
            '`server.default_subscription_type = "stream"`'
        )
    return switches


def outbox_is_on(config: dict[str, Any]) -> bool:
    """Return whether the configuration turns the outbox on.

    Raises:
        ConfigurationError: ``[outbox] enabled`` is invalid.
    """
    stated = stated_outbox_setting(config)
    return bool(_deprecated_switches(config)) if stated is None else stated


def warn_deprecated_switches(config: dict[str, Any]) -> None:
    """Emit one deprecation warning per old setting that turns the outbox on."""
    if stated_outbox_setting(config) is not None:
        return
    for slug, subject in _deprecated_switches(config).items():
        warn_from_registry(slug, subject, stacklevel=external_stacklevel())


def check_outbox_setting(domain: Domain) -> None:
    """Check the outbox setting against the subscriptions the engine would build.

    Raises:
        ConfigurationError: ``[outbox] enabled`` is invalid, a handler names an
            unknown subscription profile, a stream handler has no outbox that
            the domain accounts for, or nothing reads the outbox.
    """
    # A module-level import is circular: the server package imports the domain.
    from protean.server.subscription.planned import (  # noqa: PLC0415
        planned_subscriptions,
    )
    from protean.server.subscription.profiles import (  # noqa: PLC0415
        SubscriptionType,
    )

    stream = [
        subscription
        for subscription in planned_subscriptions(domain)
        if subscription.subscription_type == SubscriptionType.STREAM
    ]
    if not domain.has_outbox:
        _refuse_stream_without_outbox(domain, stream)
    elif not stream:
        _refuse_outbox_without_reader(domain)


def _processing_key(subscription: PlannedSubscription) -> str:
    if subscription.element_type == DomainObjects.COMMAND_HANDLER:
        return "command_processing"
    return "event_processing"


def _refuse_stream_without_outbox(
    domain: Domain, stream: list[PlannedSubscription]
) -> None:
    config = domain.config
    asynchronous = [
        subscription
        for subscription in stream
        if config[_processing_key(subscription)] != Processing.SYNC.value
    ]
    stated = stated_outbox_setting(config)
    offenders = stream if stated is None else asynchronous
    if not offenders:
        return

    # A projector has one subscription per stream category.
    handlers = "; ".join(
        dict.fromkeys(
            f"`{offender.handler_name}` ({offender.source})" for offender in offenders
        )
    )
    state = "not set" if stated is None else "`false`"
    raise ConfigurationError(
        f"These handlers use a stream subscription, and `[outbox] enabled` is "
        f"{state}: {handlers}. {_WHAT_THE_OUTBOX_DOES} " + _usable_values(asynchronous)
    )


def _usable_values(asynchronous: list[PlannedSubscription]) -> str:
    """Describe each value of ``[outbox] enabled`` the domain can use."""
    if not asynchronous:
        return (
            f"Set one of these values. {_ENABLED_TRUE} "
            "`[outbox] enabled = false` leaves it off. Stream handlers then run only under "
            "synchronous processing, in the process that raises the event or "
            "submits the command, as this domain is configured."
        )
    keys = " and ".join(
        f'`{key} = "sync"`'
        for key in sorted({_processing_key(item) for item in asynchronous})
    )
    names = ", ".join(
        dict.fromkeys(
            f"`{item.handler_name}`" for item in asynchronous if not item.needs_stream
        )
    )
    event_store = (
        " To read the event store instead, set "
        f'`subscription_type = "event_store"` on {names}.'
        if names
        else ""
    )
    return (
        f"{_ENABLED_TRUE} Set it for this domain. "
        "`[outbox] enabled = false` runs stream handlers only under synchronous processing, "
        f"so it also needs {keys}.{event_store}"
    )


def _refuse_outbox_without_reader(domain: Domain) -> None:
    from protean.server.subscription.config_resolver import (  # noqa: PLC0415
        ConfigResolver,
    )
    from protean.server.subscription.profiles import (  # noqa: PLC0415
        SubscriptionType,
    )

    default_type, _ = ConfigResolver(domain).subscription_type_choice("", None)
    if default_type == SubscriptionType.STREAM or domain.config.get("outbox", {}).get(
        "external_brokers"
    ):
        return

    setting = (
        "`enable_outbox = true`"
        if stated_outbox_setting(domain.config) is None
        else "`[outbox] enabled = true`"
    )
    raise ConfigurationError(
        f"{setting} turns the outbox on, and nothing reads what it publishes: "
        '`server.default_subscription_type` is not `"stream"`, no handler uses a '
        "stream subscription, and `[outbox] external_brokers` is empty. "
        f"{_WHAT_THE_OUTBOX_DOES} Set `[outbox] enabled = false` to turn it "
        'off. To keep it, set `subscription_type="stream"` on a handler, set '
        '`default_subscription_type = "stream"` under `[server]`, or name a broker '
        "in `external_brokers`."
    )


def refuse_async_command_without_outbox(
    command_name: str, subscription: PlannedSubscription
) -> None:
    """Raise for an asynchronous command that the engine would read from the broker.

    Call it when the outbox is off.

    Raises:
        ConfigurationError: Always.
    """
    reader = (
        f"its handler `{subscription.handler_name}` uses a stream subscription"
        if subscription.handler_name
        else "the engine reads it through a stream subscription"
    )
    raise ConfigurationError(
        f"`{command_name}` cannot be processed asynchronously: {reader} "
        f"({subscription.source}), and the outbox is off, so nothing publishes the "
        f"command to the broker. The command was not stored. {_WHAT_THE_OUTBOX_DOES} "
        "Set `[outbox] enabled = true`, process the command with "
        '`asynchronous=False`, or set `subscription_type = "event_store"` for its '
        "handler."
    )

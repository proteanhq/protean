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
    "The outbox writes each event, and each asynchronous command that a stream "
    "subscription reads, to an outbox table in the caller's transaction. The outbox "
    "processor publishes the rows to the broker that stream subscriptions read."
)
_COST = (
    "It costs outbox tables, one row per event and per such command, one more row per "
    "external broker for a published event, and a running outbox processor."
)
_ENABLED_TRUE = f"`[outbox] enabled = true` turns the outbox on. {_COST}"
_WITHOUT_IT = (
    "With the outbox off, stream handlers run only under synchronous processing, in the "
    "process that raises the event or submits the command, and `init()` raises when "
    "their messages are asynchronous."
)
_SECOND_RUN = (
    'Under `event_processing = "sync"`, a running server then also runs each stream '
    "event handler, projector and process manager a second time for the same event."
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
    flag = config.get("enable_outbox")
    # ``${VAR}`` in ``domain.toml`` arrives as a string, and "false" is truthy.
    if _checked_flag("enable_outbox", flag) if isinstance(flag, str) else flag:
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
        ConfigurationError: ``[outbox]`` is not a table, or ``enabled`` in it is
            invalid. Also when ``enabled`` is not set and ``enable_outbox`` is a
            string that spells no boolean.
    """
    stated = stated_outbox_setting(config)
    return bool(_deprecated_switches(config)) if stated is None else stated


def warn_deprecated_switches(config: dict[str, Any]) -> None:
    """Emit one deprecation warning per old setting that turns the outbox on."""
    if stated_outbox_setting(config) is not None:
        return
    for slug, subject in _deprecated_switches(config).items():
        warn_from_registry(slug, subject, stacklevel=external_stacklevel())


def published_events_stay_internal(config: dict[str, Any]) -> str | None:
    """Return why published events reach no external broker, or ``None``.

    ``None`` also covers an outbox that is off because no setting turns it on.
    """
    if not config.get("outbox", {}).get("external_brokers"):
        return (
            "Domain has published events but no external_brokers "
            "configured in outbox settings. Published events will "
            "only be dispatched internally."
        )
    if stated_outbox_setting(config) is False:
        return (
            "Domain has published events and external_brokers, but "
            "`[outbox] enabled` is false. Published events will not reach the "
            "external brokers."
        )
    return None


def check_outbox_setting(domain: Domain, *, brokers_connected: bool) -> None:
    """Check the outbox setting against the subscriptions the engine would build.

    When no setting chooses ``stream`` for a ``sequential_by`` process manager, the
    default broker decides whether it reads streams. Without connected brokers, the
    check raises nothing that depends on such a process manager, so call it again once
    they are connected.

    Raises:
        ConfigurationError: The outbox or subscription settings are invalid, a
            stream handler has no outbox that the domain accounts for, or nothing
            reads the outbox.
    """
    # A module-level import is circular: the server package imports the domain.
    from protean.server.subscription.planned import (  # noqa: PLC0415
        planned_subscriptions,
    )
    from protean.server.subscription.profiles import (  # noqa: PLC0415
        SubscriptionType,
    )

    planned = planned_subscriptions(domain, brokers_connected=brokers_connected)
    if not domain.has_outbox:
        _refuse_stream_without_outbox(
            domain,
            [
                subscription
                for subscription in planned
                if subscription.subscription_type == SubscriptionType.STREAM
            ],
        )
    elif all(
        subscription.subscription_type == SubscriptionType.EVENT_STORE
        for subscription in planned
    ):
        _refuse_outbox_without_reader(domain)


def _processing_key(subscription: PlannedSubscription) -> str:
    if subscription.element_type == DomainObjects.COMMAND_HANDLER:
        return "command_processing"
    return "event_processing"


def _is_asynchronous(config: dict[str, Any], key: str) -> bool:
    """Return whether the setting makes its messages asynchronous.

    ``process()`` runs a command in the calling process unless the value is
    ``"async"``. A commit runs event handlers there only when it is ``"sync"``.
    """
    if key == "command_processing":
        return bool(config[key] == Processing.ASYNC.value)
    return bool(config[key] != Processing.SYNC.value)


def _refuse_stream_without_outbox(
    domain: Domain, stream: list[PlannedSubscription]
) -> None:
    config = domain.config
    asynchronous = [
        subscription
        for subscription in stream
        if _is_asynchronous(config, _processing_key(subscription))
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
        f"{state}: {handlers}. {_WHAT_THE_OUTBOX_DOES} "
        + _usable_values(config, stream, asynchronous)
    )


def _usable_values(
    config: dict[str, Any],
    stream: list[PlannedSubscription],
    asynchronous: list[PlannedSubscription],
) -> str:
    """Describe each value of ``[outbox] enabled`` the domain can use."""
    runs_twice = any(
        _processing_key(item) == "event_processing" and item not in asynchronous
        for item in stream
    )
    enabled_true = f"{_ENABLED_TRUE} {_SECOND_RUN}" if runs_twice else _ENABLED_TRUE
    if not asynchronous:
        return (
            "Set one of these values. `[outbox] enabled = false` keeps this domain "
            f"running without an outbox. {_WITHOUT_IT} {enabled_true}"
        )
    keys = " and ".join(
        f'`{key} = "sync"` (now `{config[key]!r}`)'
        for key in sorted({_processing_key(item) for item in asynchronous})
    )
    locations = ", ".join(
        dict.fromkeys(item.type_location for item in asynchronous if item.type_location)
    )
    event_store = (
        " To read the event store instead, set "
        f'`subscription_type = "event_store"` {locations}.'
        if locations
        else ""
    )
    return (
        f"{enabled_true} Set it for this domain. {_WITHOUT_IT} "
        f"`[outbox] enabled = false` therefore also needs {keys}.{event_store}"
    )


def _names_external_broker(config: dict[str, Any]) -> bool:
    """Return whether ``[outbox] external_brokers`` lists a configured broker."""
    names = config.get("outbox", {}).get("external_brokers")
    return isinstance(names, list | tuple) and any(
        isinstance(name, str) and name in config.get("brokers", {}) for name in names
    )


def _refuse_outbox_without_reader(domain: Domain) -> None:
    from protean.server.subscription.config_resolver import (  # noqa: PLC0415
        ConfigResolver,
    )
    from protean.server.subscription.profiles import (  # noqa: PLC0415
        SubscriptionType,
    )

    default_type, _ = ConfigResolver(domain).subscription_type_choice("", None)
    if default_type == SubscriptionType.STREAM or _names_external_broker(domain.config):
        return

    setting = (
        "`enable_outbox = true`"
        if stated_outbox_setting(domain.config) is None
        else "`[outbox] enabled = true`"
    )
    raise ConfigurationError(
        f"{setting} turns the outbox on, and nothing reads what it publishes: "
        '`server.default_subscription_type` is not `"stream"`, no handler uses a '
        "stream subscription, and `[outbox] external_brokers` lists no broker "
        f"configured under `[brokers]`. {_WHAT_THE_OUTBOX_DOES} {_COST} Set "
        f"`[outbox] enabled = false` to turn it off. {_WITHOUT_IT} To keep it, set "
        '`subscription_type="stream"` on a handler, set '
        '`default_subscription_type = "stream"` under `[server]`, or list a '
        "configured broker in `external_brokers`."
    )


def refuse_async_command_without_outbox(
    command_name: str,
    stream_category: str,
    subscription: PlannedSubscription,
    *,
    handled_here: bool,
) -> None:
    """Raise for an asynchronous command that the engine would read from the broker.

    Call it when the outbox is off.

    Args:
        command_name: The name of the command class.
        stream_category: The stream category the command is stored in.
        subscription: The subscription on that category.
        handled_here: Whether this process has a handler for the command.

    Raises:
        ConfigurationError: Always.
    """
    reason = (
        f"`{subscription.handler_name}` is the first command handler registered for "
        f"that category and chose the subscription ({subscription.source})"
        if subscription.handler_name
        else f"The server configuration chose the subscription ({subscription.source})"
    )
    in_process = (
        "process the command with `asynchronous=False`, " if handled_here else ""
    )
    elsewhere = (
        ""
        if subscription.handler_name
        else " in the configuration of this process and of the server"
    )
    raise ConfigurationError(
        f"`{command_name}` cannot be processed asynchronously: a stream subscription "
        f"reads its stream category `{stream_category}`, and the outbox is off, so "
        "nothing publishes the command to the broker. The command was not stored. "
        f"{reason}. "
        f"{_WHAT_THE_OUTBOX_DOES} {_WITHOUT_IT} Set `[outbox] enabled = true`, "
        f'{in_process}or set `subscription_type = "event_store"` '
        f"{subscription.type_location}{elsewhere}. {_COST}"
    )

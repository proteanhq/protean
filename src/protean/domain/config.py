"""Load, merge and validate domain configuration."""

import logging
import os
import re
import tomllib
from typing import Any

from protean.exceptions import ConfigurationError
from protean.integrations.logging import DEFAULT_REDACT_KEYS
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    FALSY_FLAG_SPELLINGS,
    TRUTHY_FLAG_SPELLINGS,
    IdentityStrategy,
    IdentityType,
    Processing,
)

logger = logging.getLogger(__name__)


_CONFIG_FILENAMES = (".domain.toml", "domain.toml", "pyproject.toml")


def _find_config_file(path: str) -> str | None:
    """Return the config file that ``Config2.load_from_path`` reads for ``path``.

    Checks ``path`` and up to 2 parent directories, and in each directory
    picks the first of ``.domain.toml``, ``domain.toml`` and ``pyproject.toml``
    that exists. Returns ``None`` when none of them holds a config file.
    """
    current_dir = path
    for _ in range(3):
        for config_file in _CONFIG_FILENAMES:
            config_file_path = os.path.join(current_dir, config_file)
            if os.path.exists(config_file_path):
                return config_file_path
        current_dir = os.path.dirname(current_dir)
    return None


def _default_config() -> dict[str, Any]:
    """Return a fresh copy of the default configuration for a Protean application.

    Each call builds a new dict. A test that changes its config then changes
    only its own copy. Defaults kept on the `Domain` class could be overwritten
    by accident.
    """
    return {
        "env": None,
        "testing": None,
        "debug": None,
        "secret_key": None,
        "source_uri": None,
        "identity_strategy": IdentityStrategy.UUID.value,
        "identity_type": IdentityType.STRING.value,
        # Defaults for options a String or Text field leaves unset. A field's own
        # ``sanitize=`` wins over this value, and this value wins over the
        # framework default of False, which stores the raw input.
        "field_defaults": {
            "sanitize": False,
        },
        "databases": {
            "default": {"provider": "memory"},
            "memory": {"provider": "memory"},
        },
        "event_processing": Processing.ASYNC.value,
        "command_processing": Processing.ASYNC.value,
        # True drops stored payload fields that the current event or command
        # class no longer has. It records the dropped fields on the message
        # metadata. False raises, so a typo or schema drift is never dropped
        # unnoticed. The `lenient` meta option overrides this value per event.
        "lenient_deserialization": False,
        # The default validity window of a command, in seconds. It applies when
        # ``domain.process()`` gets no deadline or timeout. The command handler
        # must also declare no ``timeout`` option. With None, a command expires
        # only when it gets its own deadline or timeout.
        "command_default_timeout": None,
        "message_processing": Processing.ASYNC.value,
        "event_store": {
            "provider": "memory",
        },
        "caches": {
            "default": {
                "provider": "memory",
                "TTL": 300,
            }
        },
        "brokers": {"default": {"provider": "inline"}},
        "snapshot_threshold": 10,
        "enable_outbox": False,  # Deprecated. Set "enabled" under "outbox".
        "outbox": {
            # True or False. None means not set: the outbox is off, unless a
            # deprecated setting turns it on.
            "enabled": None,
            "broker": "default",
            "external_brokers": [],  # Broker names for published event dispatch.
            "messages_per_tick": 50,
            "tick_interval": 0.01,  # In seconds.
            "max_tick_interval": None,  # Cap for adaptive backoff. None keeps a fixed tick.
            "retry": {
                "max_attempts": 3,
                "base_delay_seconds": 1,
                "max_backoff_seconds": 60,
                "backoff_multiplier": 2,
                "jitter": True,
                "jitter_factor": 0.25,
            },
            "cleanup": {
                "published_retention_hours": 168,
                "abandoned_retention_hours": 720,
                # Processor ticks between cleanup runs, capped at 10000.
                "cleanup_interval_ticks": 86400,
                "batch_size": 5000,  # Rows each bounded cleanup batch deletes.
            },
        },
        "server": {
            # The subscription type and profile for a handler that sets none.
            # In development, use "event_store". In production, use "stream".
            # It needs Redis. It adds scaling, retries and a dead letter queue.
            "default_subscription_type": "event_store",  # Or "stream".
            "default_subscription_profile": None,  # None uses the defaults.
            # Subscription-specific settings override the next two values.
            "messages_per_tick": 100,
            "tick_interval": 0,  # 0 turns tick polling off, so reads block.
            # Graceful drain window, in seconds. On shutdown the engine stops
            # taking new work and waits this long for in-flight message handlers
            # to finish before it cancels them. The multi-worker Supervisor and
            # the --reload watcher wait this window plus a margin before they
            # SIGKILL a worker.
            "drain_timeout": 10,
            # Seconds a Redis stream entry must sit unacknowledged before a
            # starting consumer claims it from a consumer that stopped. Keep it
            # above circuit_breaker_reset_seconds and the longest batch, so a
            # live consumer's in-flight entries are never claimed.
            "reclaim_idle_seconds": 120,
            "event_store_subscription": {
                "position_update_interval": 10,
                "max_retries": 3,  # Retries before the position is marked exhausted.
                "retry_delay_seconds": 1,  # Delay between recovery retries.
                "enable_recovery": True,  # Recovers failed positions.
                "recovery_interval_seconds": 30,
                # max_tick_interval is the longest idle wait between reads. It
                # defaults to 1 second, or to tick_interval when that is longer.
                # A value of 0 turns the idle backoff off. The key stays out of
                # this dict so the subscription can tell an unset key from a set
                # one.
            },
            "stream_subscription": {
                "blocking_timeout_ms": 100,
                # Attempts in total for a failing message, the first included.
                "max_retries": 3,
                "retry_delay_seconds": 1,
                "enable_dlq": True,
            },
            # Subscribers read these messages from external brokers.
            "broker_subscription": {
                # Attempts in total for a failing message, the first included.
                "max_retries": 3,
                "retry_delay_seconds": 1,
                "enable_dlq": True,
            },
            # Retries an ExpectedVersionError inside the handler, before the
            # error reaches the subscription's retries and dead letter queue.
            "version_retry": {
                "enabled": True,
                "max_retries": 3,
                "base_delay_seconds": 0.05,
                "max_delay_seconds": 1.0,
            },
            # Retries a handler that fails with a transient infrastructure error.
            # Examples are a dropped connection, a timeout or an email gateway
            # failure. The retries happen before the error reaches the
            # subscription's retries and dead letter queue. A handler's
            # `retries`, `backoff` and `retry_exceptions` options override these
            # values.
            "transient_retry": {
                "enabled": False,
                "max_retries": 3,
                "backoff": "exponential",  # Or "linear" or "fixed".
                "base_delay_seconds": 0.1,
                "max_delay_seconds": 5.0,
                # A retry has to have a chance of success, so only transient
                # exceptions go here, as dotted paths or bare builtin names.
                "exceptions": [
                    "builtins.ConnectionError",
                    "builtins.TimeoutError",
                    "protean.exceptions.SendError",
                ],
            },
            # Lease and polling settings for partitioned streams. The keys are
            # lease_ttl_ms, heartbeat_interval_seconds, poll_interval_seconds and
            # reap_idle_ms.
            "partitioning": {},
            # Keys are handler names such as "OrderEventHandler". A value sets any
            # of profile, subscription_type and the subscription config options.
            "subscriptions": {},
            # Custom subscription profiles. Keys are profile names, and values are
            # dicts of subscription config overrides. A profile with
            # `inherits = "<built-in>"` takes its defaults from a built-in profile
            # (production, fast, batch, debug or projection). Without `inherits`
            # the base is the hardcoded defaults. Allowed fields are
            # subscription_type, messages_per_tick, tick_interval,
            # blocking_timeout_ms, max_retries, retry_delay_seconds, enable_dlq,
            # position_update_interval and origin_stream. A custom profile that
            # reuses a built-in name raises ConfigurationError. A custom profile
            # name is valid wherever a built-in name is: a per-handler `profile`, a
            # handler's subscription_profile class keyword, or
            # default_subscription_profile. The server-level settings above override
            # the fields of the profile that default_subscription_profile names.
            "profiles": {},
            # Periodic trimming of dead letter queue streams, with depth alerts.
            "dlq": {
                "enabled": False,
                "retention_hours": 168,
                "alert_threshold": 100,  # Warns when the depth reaches this count.
                "alert_callback": None,  # Dotted path to a callable.
                "check_interval_seconds": 60,
            },
            # Health check HTTP server for Kubernetes liveness and readiness probes.
            "health": {
                "enabled": True,
                # Loopback by default, as the Observatory binds. Set
                # host = "0.0.0.0" to expose the probes off the host.
                "host": "127.0.0.1",
                "port": 8080,
                # When the port is taken, the engine tries the next one: 8081,
                # 8082 and so on. Several engines can then share a host.
                "port_auto_increment": False,
            },
            # Two-lane routing. Production messages flow through the primary
            # stream. Bulk and migration messages go to a separate backfill
            # stream. The outbox, the stream subscription and dead letter queue
            # processing all follow the same two lanes.
            "priority_lanes": {
                "enabled": False,
                "threshold": 0,  # A priority below this goes to the backfill lane.
                "backfill_suffix": "backfill",  # For the backfill stream and its DLQ.
            },
        },
        "idempotency": {
            "redis_url": None,  # Such as "redis://localhost:6379/5".
            "ttl": 86400,  # Seconds a success entry lives.
            "error_ttl": 60,  # Seconds an error entry lives.
        },
        # Consume-side idempotency for projectors and subscribers. It keeps
        # ProcessedMessage markers, apart from the command idempotency store
        # above. The decision record (ADR-0017) gives the design.
        "consume_idempotency": {
            "cleanup": {
                "retention_hours": 168,  # Older markers are pruned.
                "batch_size": 5000,  # Rows each bounded cleanup batch deletes.
            },
        },
        "logging": {
            "level": "",  # Empty uses the environment's level from _ENV_LEVEL_MAP.
            "format": "auto",  # Or "console" or "json".
            # A path turns on rotating file handlers. Empty means stdout only.
            "log_dir": "",
            "log_file_prefix": "protean",
            "max_bytes": 10485760,
            "backup_count": 5,
            "slow_handler_threshold_ms": 500,
            "slow_query_threshold_ms": 100,
            "slow_query_truncate_chars": 500,
            "redact": list(DEFAULT_REDACT_KEYS),
            "per_logger": {},
            # Opt-in tail sampling for wide events. When it is off, every
            # wide event that ``access.scope`` lets through is kept.
            "sampling": {
                "enabled": False,
                "default_rate": 0.05,
                "always_keep_errors": True,
                "always_keep_slow": True,
                "critical_streams": [],
            },
            # Which handler runs log a line when they complete in time.
            "access": {
                "scope": "always",  # Or "server".
            },
            # Wide events for HTTP requests, on protean.access.http. When it is on,
            # each FastAPI request through DomainContextMiddleware emits one.
            "http": {
                "enabled": True,
                "log_request_headers": False,
                "log_response_headers": False,
                "exclude_paths": [],
            },
        },
        "telemetry": {
            "enabled": False,
            "service_name": None,  # None uses the domain name.
            "exporter": "otlp",
            "endpoint": None,
            "resource_attributes": {},
        },
        # Lint settings (such as `level`, `suppressions` and `rules`) read by
        # `protean check` and `protean verify`. The IR builder reads every
        # setting except `level`.
        "lint": {},
        # Observatory settings, such as `trace_retention_days`.
        "observatory": {},
        "custom": {},
    }


class ConfigAttribute:
    """Descriptor that reads and writes a key of the owner's ``config``."""

    def __init__(self, name: str) -> None:
        self.__name__ = name

    def __get__(self, obj: Any, type: Any = None) -> Any:
        return obj.config[self.__name__]

    def __set__(self, obj: Any, value: Any) -> None:
        obj.config[self.__name__] = value


# A key outside this set is a typo. Without the check, the merged default would
# stay in force and drop the operator's setting without a warning.
_FIELD_DEFAULT_KEYS = frozenset({"sanitize"})


def _validate_field_defaults(config: dict[str, Any]) -> None:
    """Reject a malformed ``[field_defaults]`` section at config load time.

    When ``field_defaults.sanitize`` is true, Protean runs ``bleach.clean()`` on a
    String or Text field that leaves ``sanitize`` unset. A malformed section, such
    as ``field_defaults = false`` or ``sanitize = "maybe"``, raises. Read as "do
    not sanitize", an operator's typo would fail open on a security setting.

    Call it after env-var substitution. A ``${VAR}`` placeholder is then judged by
    the value it resolves to.

    Raises:
        ConfigurationError: The section is not a table, has an unknown key, or
            sets ``sanitize`` to a value that is neither a boolean nor an
            accepted string spelling. The message names the key and the
            accepted values.
    """
    if "field_defaults" not in config:
        return

    section = config["field_defaults"]
    if not isinstance(section, dict):
        raise ConfigurationError(
            f"`field_defaults` must be a table, got {type(section).__name__}",
            code=DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS,
            location="Config2 ([field_defaults])",
        )

    # ``load_from_dict`` accepts any dictionary. A key can be a non-string, or the
    # keys can mix types that ``sorted`` cannot order. Converting each key to text
    # keeps the error a ConfigurationError instead of a raw TypeError.
    unknown = sorted(str(key) for key in set(section) - _FIELD_DEFAULT_KEYS)
    if unknown:
        raise ConfigurationError(
            f"`field_defaults` has no key(s) {', '.join(unknown)}. "
            f"Known keys: {', '.join(sorted(_FIELD_DEFAULT_KEYS))}.",
            code=DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS,
            location="Config2 ([field_defaults])",
        )

    if "sanitize" not in section:
        return

    raw = section["sanitize"]
    if isinstance(raw, bool):
        return
    if isinstance(raw, str):
        spelling = raw.strip().lower()
        if spelling in TRUTHY_FLAG_SPELLINGS or spelling in FALSY_FLAG_SPELLINGS:
            return

    accepted = ", ".join(
        sorted(TRUTHY_FLAG_SPELLINGS) + sorted(FALSY_FLAG_SPELLINGS - {""})
    )
    raise ConfigurationError(
        f"`field_defaults.sanitize` must be a boolean, got {raw!r}. "
        f"Accepted string spellings: {accepted}, and the empty string "
        "(what `${VAR|}` resolves to), which reads as false.",
        code=DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS,
        location="Config2 ([field_defaults] sanitize)",
    )


def _table(value: Any, section: str) -> dict[str, Any]:
    """Return *value*, and raise ``ConfigurationError`` when it is not a table."""
    if not isinstance(value, dict):
        raise ConfigurationError(
            f"The configuration section [{section}] must be a table, got {value!r}"
        )
    return value


def _is_plain_setting(name: str) -> bool:
    """Return whether *name* is a Protean setting whose default is not a table.

    When ``PROTEAN_ENV`` names such a setting, a value that is not a table is the
    setting itself.
    """
    defaults = _default_config()
    return name in defaults and not isinstance(defaults[name], dict)


class Config2(dict[str, Any]):
    """Domain configuration, merged over the defaults with env-var substitution."""

    ENV_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")

    def from_object(self, obj: object) -> None:
        """Update the configuration from a module, a class or a dict.

        From a module or a class, only uppercase attributes load, as in Flask.

        Raises:
            ConfigurationError: The result has a malformed ``[field_defaults]``
                section, or ``obj`` is a dict and the key that ``PROTEAN_ENV``
                names holds a value that is not a table. A setting whose
                default is not a table, such as ``testing``, may hold
                another value.
        """
        if isinstance(obj, dict):
            self.update(self._normalize_config(obj))
        else:
            for key in dir(obj):
                if key.isupper():
                    self[key.lower()] = getattr(obj, key)

        # Without this check, a malformed `field_defaults` set here would raise only
        # when an unset field validates. It would never raise if no such field is
        # built.
        _validate_field_defaults(self)

    @classmethod
    def load_from_dict(cls, config: dict[str, Any] | None = None) -> "Config2":
        """Load configuration from a dictionary, or the defaults when it is None.

        Raises:
            ConfigurationError: The result has a malformed ``[field_defaults]``
                section, or the key that ``PROTEAN_ENV`` names holds a value
                that is not a table. A setting whose default is not a table,
                such as ``testing``, may hold another value.
        """
        if config is None:
            config = _default_config()
        normalized = cls._normalize_config(config)
        _validate_field_defaults(normalized)
        return cls(**normalized)

    @classmethod
    def load_from_path(cls, path: str) -> "Config2":
        """Load configuration from the first config file found from ``path``.

        Looks in ``path`` and up to 2 parent directories. In each, it reads the
        first of ``.domain.toml``, ``domain.toml`` and ``pyproject.toml`` that
        exists. From ``pyproject.toml`` it reads only the ``tool.protean``
        section. Returns the default configuration when no config file exists.

        Raises:
            ConfigurationError: An env var in the file is unset and has no
                default, the ``[field_defaults]`` section is malformed, or a
                section that must be a table holds another value: ``tool`` or
                ``tool.protean`` in ``pyproject.toml``, or the section that
                ``PROTEAN_ENV`` names. When ``PROTEAN_ENV`` names a setting
                whose default is not a table, such as ``testing``, the key may
                hold another value.
        """
        config_file_name = _find_config_file(path)
        if not config_file_name:
            return cls(**_default_config())

        config_dict = {}
        with open(config_file_name, "rb") as f:
            config_dict = tomllib.load(f)

            if config_file_name.endswith("pyproject.toml"):
                tool = _table(config_dict.get("tool", {}), "tool")
                config_dict = _table(tool.get("protean", {}), "tool.protean")

            config_dict = cls._normalize_config(config_dict)

        config_dict = cls._load_env_vars(config_dict)

        _validate_field_defaults(config_dict)

        return cls(**config_dict)

    @classmethod
    def _normalize_config(cls, config: dict[str, Any]) -> dict[str, Any]:
        environment = os.environ.get("PROTEAN_ENV") or None

        keys = _default_config().keys()
        finalized_config = {key: value for key, value in config.items() if key in keys}

        finalized_config = cls._deep_merge(_default_config(), finalized_config)

        if environment and environment in config:
            overlay = config[environment]
            if isinstance(overlay, dict) or not _is_plain_setting(environment):
                finalized_config = cls._deep_merge(
                    finalized_config, _table(overlay, environment)
                )

        return finalized_config

    @classmethod
    def _deep_merge(
        cls, dict1: dict[str, Any], dict2: dict[str, Any]
    ) -> dict[str, Any]:
        result = dict1.copy()
        for key, value in dict2.items():
            if (
                key in result
                and isinstance(result[key], dict)
                and isinstance(value, dict)
            ):
                result[key] = cls._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    @classmethod
    def _load_env_vars(cls, config: dict[str, Any]) -> dict[str, Any]:
        """Replace env vars in string values, nested dicts and lists, in place."""
        for key, value in config.items():
            if isinstance(value, str):
                config[key] = cls._replace_env_var(value)
            elif isinstance(value, dict):
                config[key] = cls._load_env_vars(value)
            elif isinstance(value, list):
                config[key] = [
                    cls._replace_env_var(item) if isinstance(item, str) else item
                    for item in value
                ]

        return config

    @classmethod
    def _replace_env_var(cls, value: str) -> str:
        """Replace each ``${VAR}`` placeholder in a string with the env var's value.

        A ``${VAR|default}`` placeholder falls back to ``default`` when the env var
        is unset. A string can hold several placeholders mixed with static text, such as
        ``"attr-${ENV_VAR1|default-value1} ${ENV_VAR2}"``. A string with none is
        returned as is.

        Raises:
            ConfigurationError: A placeholder names an unset env var and has no
                default.
        """
        match = cls.ENV_VAR_PATTERN.search(value)
        while match:
            matched_string = match.group(1)

            if "|" in matched_string:
                env_var, default_value = matched_string.split("|", 1)
                env_value = os.getenv(env_var, default_value)
            else:
                env_value = os.getenv(matched_string)

            if env_value is None:
                raise ConfigurationError(
                    f"Environment variable {matched_string} is not set",
                    code=DiagnosticCode.CONFIG_UNRESOLVED_ENV_VAR,
                    location=f"Config2._replace_env_var (${{{matched_string}}})",
                )

            value = value.replace(f"${{{matched_string}}}", env_value)
            match = cls.ENV_VAR_PATTERN.search(value)

        return value

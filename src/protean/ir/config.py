"""Settings for IR compatibility checks, read from the optional `.protean/config.toml`.

Usage::

    from protean.ir.config import load_config

    config = load_config(".protean")
    if config.strictness == "off":
        ...  # skip compatibility checking
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from protean._deprecation import external_stacklevel, warn_from_registry

__all__ = [
    "CompatConfig",
    "load_config",
]

_CONFIG_FILENAME = "config.toml"
_STRICTNESS_VALUES = frozenset({"strict", "warn", "off"})


@dataclass(frozen=True)
class CompatConfig:
    """Settings for IR compatibility checks.

    Attributes:
        strictness: The response to breaking changes. ``"strict"`` treats them
            as errors (exit code 1), ``"warn"`` reports them and allows the
            operation, and ``"off"`` skips compatibility checking.
        exclude: Fully-qualified names of elements to leave out of the
            compatibility report. The published-event contract check ignores
            this list. A contract break on an excluded published event still
            counts as breaking.
        staleness_enabled: When ``False``, the staleness check reports the IR
            as fresh without comparing checksums.
        domains: Logical domain names mapped to module paths, from the
            ``[domains]`` section of ``config.toml``. When it is non-empty and
            no ``--domain`` argument is given, the CLI hooks check every domain
            in it.

    Raises:
        ValueError: If ``strictness`` is not one of the three values,
            ``staleness_enabled`` is not a bool, or ``domains`` is not a dict.
    """

    strictness: str = "strict"
    exclude: tuple[str, ...] = ()
    staleness_enabled: bool = True
    domains: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Check the type first: an unhashable value such as a TOML array would
        # raise TypeError from the set membership test below.
        if (
            not isinstance(self.strictness, str)
            or self.strictness not in _STRICTNESS_VALUES
        ):
            raise ValueError(
                f"Invalid strictness value: {self.strictness!r}. "
                f"Must be one of: {', '.join(sorted(_STRICTNESS_VALUES))}"
            )
        if not isinstance(self.staleness_enabled, bool):
            raise ValueError("staleness_enabled must be a boolean")
        if not isinstance(self.domains, dict):
            raise ValueError("domains must be a mapping of name → module path")

    def is_excluded(self, fqn: str) -> bool:
        """Return ``True`` if *fqn* matches any entry in ``exclude``."""
        return fqn in self.exclude


def load_config(protean_dir: Path | str = ".protean") -> CompatConfig:
    """Load the compatibility settings from *protean_dir*/config.toml.

    Returns the defaults when the file does not exist. Warns when the file
    sets the deprecated ``min_versions_before_removal`` key, which has no
    effect.

    Raises:
        ValueError: If the file exists but is malformed or contains invalid
            values.
    """
    config_path = Path(protean_dir) / _CONFIG_FILENAME

    if not config_path.exists():
        return CompatConfig()

    try:
        raw = config_path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Could not read {config_path}: {exc}") from exc

    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML in {config_path}: {exc}") from exc

    return _parse_config(data)


def _parse_config(data: dict[str, Any]) -> CompatConfig:
    compat = _require_table(data.get("compatibility", {}), "compatibility")
    staleness = _require_table(data.get("staleness", {}), "staleness")
    deprecation = _require_table(
        compat.get("deprecation", {}), "compatibility.deprecation"
    )

    kwargs: dict[str, Any] = {}

    if "strictness" in compat:
        kwargs["strictness"] = compat["strictness"]

    if "exclude" in compat:
        kwargs["exclude"] = _parse_exclude(compat["exclude"])

    if "min_versions_before_removal" in deprecation:
        warn_from_registry(
            "min_versions_before_removal",
            "`[compatibility.deprecation] min_versions_before_removal` in "
            "`.protean/config.toml`",
            stacklevel=external_stacklevel(),
        )

    if "enabled" in staleness:
        kwargs["staleness_enabled"] = _parse_staleness_enabled(staleness["enabled"])

    domains = _parse_domains(data.get("domains", {}))
    if domains:
        kwargs["domains"] = domains

    return CompatConfig(**kwargs)


def _require_table(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a TOML table, not " + type(value).__name__)
    return value


def _parse_exclude(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(e, str) for e in value):
        raise ValueError("compatibility.exclude must be a list of strings")
    return tuple(value)


def _parse_staleness_enabled(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError("staleness.enabled must be a boolean")
    return value


def _parse_domains(value: Any) -> dict[str, str]:
    domains = _require_table(value, "domains")
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in domains.items()):
        raise ValueError(
            'domains entries must be string key-value pairs (name = "module.path")'
        )
    return dict(domains)

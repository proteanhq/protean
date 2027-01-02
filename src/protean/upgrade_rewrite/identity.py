"""Read a domain's identity settings without importing the project."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from protean.domain.config import Config2, _is_plain_setting
from protean.upgrade_rewrite.config_writes import config_writes
from protean.upgrade_rewrite.project import DomainInfo, Project
from protean.upgrade_rewrite.providers import (
    config_argument,
    config_tables,
    config_unsettled,
)
from protean.utils import IdentityStrategy, IdentityType

_KEYS = ("identity_strategy", "identity_type")


@dataclass(frozen=True)
class IdentitySettings:
    """The ``identity_strategy`` and ``identity_type`` values of one domain."""

    strategy: str
    type: str


def identity_settings(project: Project, file: Path) -> IdentitySettings | None:
    """Return the identity settings of the domain that holds ``file``.

    A file outside every domain folder takes the config file found from its own
    folder. The defaults apply when there is no config file. ``None`` means the
    source does not settle the values: a ``config=`` or a config file the pass
    cannot read, a value Protean does not define, or domains that share a folder
    and disagree. A file outside every domain folder also gets ``None`` when one of
    its ``unowned_domains`` passes a ``config=`` whose identity settings differ from
    the config file, or unpacks arguments that may hold a ``config``. A statement
    that can change either value after the ``Domain(...)`` call gives ``None`` too.

    Raises:
        ConfigurationError: An identity value names an unset environment
            variable and gives no default.
    """
    settings = _stated_settings(project, file)
    if settings is None:
        return None
    domains = project.folder_domains(file) or project.unowned_domains(file)
    current = dict(zip(_KEYS, (settings.strategy, settings.type), strict=True))
    changed = any(
        write.changes((key,), value)
        for write in config_writes(project)
        if any(write.info is info for info in domains)
        for key, value in current.items()
    )
    return None if changed else settings


def _stated_settings(project: Project, file: Path) -> IdentitySettings | None:
    """Return the settings that the config file and each ``Domain(...)`` call state."""
    domains = project.folder_domains(file)
    if not domains:
        settings = _from_file(project, project.resolved(file).parent)
        passed = {
            _domain_settings(project, info)
            for info in project.unowned_domains(file)
            if config_unsettled(info.call) or config_argument(info.call) is not None
        }
        return settings if passed <= {settings} else None
    found = {_domain_settings(project, info) for info in domains}
    return found.pop() if len(found) == 1 else None


def _domain_settings(project: Project, info: DomainInfo) -> IdentitySettings | None:
    call = info.call
    if config_unsettled(call):
        return None
    config = config_argument(call)
    if config is None:
        return _from_file(project, info.folder)
    values = _literal_config(config, os.environ.get("PROTEAN_ENV") or None)
    return _settings(Config2._normalize_config(values)) if values is not None else None


def _from_file(project: Project, folder: Path) -> IdentitySettings | None:
    tables = config_tables(project, folder)
    if tables is None:
        return None
    config = Config2._normalize_config(tables)
    # Another key may name a variable that only the running application sets.
    for key in _KEYS:
        if isinstance(config[key], str):
            config[key] = Config2._replace_env_var(config[key])
    return _settings(config)


def _literal_config(
    expression: ast.expr, environment: str | None
) -> dict[str, Any] | None:
    """Return the identity values of a dict literal, its ``environment`` section included.

    A constant under ``environment`` is skipped when the name is a plain setting,
    such as ``testing``. ``None`` means the expression is not a dict literal, a key
    is not a constant, an identity value is not a string literal, or any other value
    under ``environment`` cannot be read.
    """
    if not isinstance(expression, ast.Dict):
        return None
    values: dict[str, Any] = {}
    for key, value in zip(expression.keys, expression.values, strict=True):
        if not isinstance(key, ast.Constant):
            return None
        found: str | dict[str, Any] | None
        if key.value in _KEYS:
            found = _string_literal(value)
        elif environment is None or key.value != environment:
            continue
        elif _is_constant_setting(environment, value):
            # Python keeps the last value of a repeated key, so an earlier table is void.
            values.pop(environment, None)
            continue
        else:
            found = _literal_config(value, None)
        if found is None:
            return None
        values[key.value] = found
    return values


def _is_constant_setting(name: str, value: ast.expr) -> bool:
    """Return whether ``value`` is a constant and ``name`` is a plain setting."""
    return isinstance(value, ast.Constant) and _is_plain_setting(name)


def _string_literal(expression: ast.expr) -> str | None:
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return expression.value
    return None


def _settings(config: dict[str, Any]) -> IdentitySettings | None:
    strategy, identity_type = (config[key] for key in _KEYS)
    if strategy not in [member.value for member in IdentityStrategy]:
        return None
    if identity_type not in [member.value for member in IdentityType]:
        return None
    return IdentitySettings(strategy, identity_type)

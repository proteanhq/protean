"""Read a domain's identity settings without importing the project."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from protean.domain.config import Config2, _find_config_file
from protean.upgrade_rewrite.project import DomainInfo, Project
from protean.utils import IdentityStrategy, IdentityType

_KEYS = ("identity_strategy", "identity_type")
# The position of ``config`` in a ``Domain(...)`` call.
_CONFIG_POSITION = 2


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
    the config file, or unpacks arguments that may hold a ``config``.

    Raises:
        ConfigurationError: An identity value names an unset environment
            variable and gives no default.
    """
    domains = project.folder_domains(file)
    if not domains:
        settings = _from_file(project, file.resolve().parent)
        passed = {
            _domain_settings(project, info)
            for info in project.unowned_domains(file)
            if _config_unsettled(info.call) or _config_argument(info.call) is not None
        }
        return settings if passed <= {settings} else None
    found = {_domain_settings(project, info) for info in domains}
    return found.pop() if len(found) == 1 else None


def _domain_settings(project: Project, info: DomainInfo) -> IdentitySettings | None:
    call = info.call
    if _config_unsettled(call):
        return None
    config = _config_argument(call)
    if config is None:
        return _from_file(project, info.folder)
    values = _literal_config(config, os.environ.get("PROTEAN_ENV") or None)
    return _settings(Config2._normalize_config(values)) if values is not None else None


def _config_unsettled(call: ast.Call) -> bool:
    """Return whether ``call`` unpacks arguments that may hold ``config``."""
    if any(isinstance(argument, ast.Starred) for argument in call.args):
        return True
    # Python refuses a second ``config``, so ``**options`` cannot replace a stated one.
    stated = len(call.args) > _CONFIG_POSITION or any(
        keyword.arg == "config" for keyword in call.keywords
    )
    return not stated and any(keyword.arg is None for keyword in call.keywords)


def _config_argument(call: ast.Call) -> ast.expr | None:
    """Return the value that ``call`` passes as ``config``, or ``None`` for an absent or ``None`` one."""
    config = next((k.value for k in call.keywords if k.arg == "config"), None)
    if config is None and len(call.args) > _CONFIG_POSITION:
        config = call.args[_CONFIG_POSITION]
    if isinstance(config, ast.Constant) and config.value is None:
        return None
    return config


def _from_file(project: Project, folder: Path) -> IdentitySettings | None:
    path = _find_config_file(str(folder))
    if path is None:
        return _settings(Config2._normalize_config({}))
    tables: Any = project.config(Path(path))
    if Path(path).name == "pyproject.toml":
        for section in ("tool", "protean"):
            tables = tables.get(section, {}) if isinstance(tables, dict) else None
    if not isinstance(tables, dict):
        return None
    environment = os.environ.get("PROTEAN_ENV")
    if environment and not isinstance(tables.get(environment, {}), dict):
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

    ``None`` means the expression is not a dict literal, a key is not a constant, or
    an identity value is not a string literal.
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
        elif environment is not None and key.value == environment:
            found = _literal_config(value, None)
        else:
            continue
        if found is None:
            return None
        values[key.value] = found
    return values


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

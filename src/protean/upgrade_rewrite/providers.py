"""Read a domain's configuration, and the database adapter it names, from the source."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from protean.domain.config import Config2, _find_config_file, _is_plain_setting
from protean.exceptions import ConfigurationError
from protean.upgrade_rewrite.config_writes import config_writes
from protean.upgrade_rewrite.project import DomainInfo, Project

# The position of ``config`` in a ``Domain(...)`` call.
_CONFIG_POSITION = 2


class _Unsettled(Enum):
    """Stand in for a config value that only the running application knows."""

    VALUE = "unsettled"


@dataclass(frozen=True)
class Adapter:
    """The adapter that a database's ``provider`` key names, or why it is unknown."""

    name: str | None
    reason: str = ""


def adapter(project: Project, file: Path, database: str) -> Adapter:
    """Return the adapter that ``database`` uses in the domain that holds ``file``.

    A file outside every domain folder takes the config file found from its own
    folder, together with the ``config=`` of each of its ``unowned_domains``. The
    adapter is unknown when a statement can change it in the config of the domain.
    """
    found = _configured(project, file, database)
    if found.name is None:
        return found
    domains = project.folder_domains(file) or project.unowned_domains(file)
    for write in config_writes(project):
        if any(write.info is info for info in domains) and write.changes(
            ("databases", database, "provider"), found.name
        ):
            return Adapter(
                None, f"`{write.place}` changes the config of `{write.info.name}`"
            )
    return found


def _configured(project: Project, file: Path, database: str) -> Adapter:
    """Return the adapter that the config file and each ``Domain(...)`` call state."""
    domains = project.folder_domains(file)
    if domains:
        found = {_of_domain(project, info, database) for info in domains}
    else:
        tables = config_tables(project, project.resolved(file).parent)
        found = {_of_tables(tables, database)}
        found |= {
            _of_domain(project, info, database)
            for info in project.unowned_domains(file)
            if config_unsettled(info.call) or config_argument(info.call) is not None
        }
    if len(found) == 1:
        return found.pop()
    unknown = [each for each in found if each.name is None]
    if unknown:
        return min(unknown, key=lambda each: each.reason)
    return Adapter(None, f"the project's domains configure `{database}` differently")


def config_unsettled(call: ast.Call) -> bool:
    """Return whether ``call`` unpacks arguments that may hold ``config``."""
    if any(isinstance(argument, ast.Starred) for argument in call.args):
        return True
    # Python refuses a second ``config``, so ``**options`` cannot replace a stated one.
    stated = len(call.args) > _CONFIG_POSITION or any(
        keyword.arg == "config" for keyword in call.keywords
    )
    return not stated and any(keyword.arg is None for keyword in call.keywords)


def config_argument(call: ast.Call) -> ast.expr | None:
    """Return the value that ``call`` passes as ``config``, or ``None`` for an absent or ``None`` one."""
    config = next((k.value for k in call.keywords if k.arg == "config"), None)
    if config is None and len(call.args) > _CONFIG_POSITION:
        config = call.args[_CONFIG_POSITION]
    if isinstance(config, ast.Constant) and config.value is None:
        return None
    return config


def config_tables(project: Project, folder: Path) -> dict[str, Any] | None:
    """Return the tables of the config file found from ``folder``, before the defaults merge.

    No config file gives an empty dict. ``None`` means the pass cannot read the file.
    """
    path = _find_config_file(str(folder))
    if path is None:
        return {}
    tables: Any = project.config(Path(path))
    if Path(path).name == "pyproject.toml":
        for section in ("tool", "protean"):
            tables = tables.get(section, {}) if isinstance(tables, dict) else None
    if not isinstance(tables, dict):
        return None
    return tables if _overlay_readable(tables) else None


def _overlay_readable(tables: dict[str, Any]) -> bool:
    """Return whether the loader accepts the value under the name in ``PROTEAN_ENV``.

    An unsettled value is not readable, because the source reader does not evaluate it.
    """
    environment = os.environ.get("PROTEAN_ENV")
    if not environment:
        return True
    value = tables.get(environment, {})
    return isinstance(value, dict) or (
        value is not _Unsettled.VALUE and _is_plain_setting(environment)
    )


def _of_domain(project: Project, info: DomainInfo, database: str) -> Adapter:
    if config_unsettled(info.call):
        return Adapter(
            None, f"the `Domain(...)` call of `{info.name}` unpacks arguments"
        )
    config = config_argument(info.call)
    if config is None:
        return _of_tables(config_tables(project, info.folder), database)
    values = _literal_tables(config)
    if values is None or not _overlay_readable(values):
        return Adapter(None, f"the `config` of `{info.name}` is not a dict literal")
    return _of_tables(values, database)


def _literal_tables(expression: ast.expr) -> dict[str, Any] | None:
    """Return the tables of a dict literal, or ``None`` when a key is not a literal."""
    if not isinstance(expression, ast.Dict):
        return None
    tables: dict[str, Any] = {}
    for key, value in zip(expression.keys, expression.values, strict=True):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            return None
        if isinstance(value, ast.Dict):
            nested = _literal_tables(value)
            tables[key.value] = _Unsettled.VALUE if nested is None else nested
        else:
            tables[key.value] = (
                value.value if isinstance(value, ast.Constant) else _Unsettled.VALUE
            )
    return tables


def _of_tables(tables: dict[str, Any] | None, database: str) -> Adapter:
    if tables is None:
        return Adapter(None, "the command cannot read the config file")
    found = _provider(Config2._normalize_config(tables), database)
    if found.name is None:
        return found
    active = os.environ.get("PROTEAN_ENV")
    known = Config2._normalize_config({})
    for section, values in tables.items():
        if section in known or section == active or not isinstance(values, dict):
            continue
        entry = _entry(values, database)
        if "provider" in entry and _provider(values, database) != found:
            return Adapter(
                None,
                f"the `{section}` section of the config names another provider for "
                f"`{database}`",
            )
    return found


def _entry(config: dict[str, Any], database: str) -> dict[str, Any]:
    """Return the settings of ``database``, empty when the config holds no table for it."""
    databases = config.get("databases")
    entry = databases.get(database) if isinstance(databases, dict) else None
    return entry if isinstance(entry, dict) else {}


def _provider(config: dict[str, Any], database: str) -> Adapter:
    value = _entry(config, database).get("provider")
    if not isinstance(value, str):
        return Adapter(
            None, f"the config names no provider the command can read for `{database}`"
        )
    # Another key may name a variable that only the running application sets.
    try:
        return Adapter(Config2._replace_env_var(value))
    except ConfigurationError as exc:
        return Adapter(None, f"the provider of `{database}` is unknown: {exc}")

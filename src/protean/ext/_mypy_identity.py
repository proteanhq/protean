"""Read the identity type of a project's domains for the mypy plugin."""

import os
import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from protean.domain.config import _CONFIG_FILENAMES, Config2, _find_config_file
from protean.exceptions import ConfigurationError
from protean.utils import IdentityType

_IDENTITY_TYPES = frozenset(member.value for member in IdentityType)

# The ``[tool.protean]`` header, or the header of a table in it, as TOML lets it be spaced.
_SECTION_HEADER = re.compile(rb"""tool["']?\s*\.\s*["']?protean""")

# Stands for the identity type of a config file that gives the plugin no usable type.
_UNREADABLE = "unreadable"


@dataclass(frozen=True)
class DomainIdentity:
    """The identity types that a project's config files set."""

    # Each config file, relative to the mypy config file's folder, with its type.
    sources: dict[str, str] = field(default_factory=dict)
    # The loader's message when it refuses the file of the mypy config's own folder.
    error: str | None = None

    @property
    def identity_type(self) -> IdentityType | None:
        """The one identity type of the project, or ``None`` when the files give no single type."""
        types = set(self.sources.values()) or {IdentityType.STRING.value}
        if len(types) > 1 or _UNREADABLE in types:
            return None
        return IdentityType(types.pop())


def read_domain_identity(root: Path) -> DomainIdentity:
    """Read the identity type from the config files of *root* and the folders below it.

    The file of *root* is the one ``Domain`` reads from there, so it can sit in a
    folder above *root*.
    """
    sources: dict[str, str] = {}
    error = None
    main = _find_config_file(str(root))
    if main is not None and _configures_protean(Path(main)):
        identity_type, error = _load(root, Path(main))
        sources[_readable_name(os.path.relpath(main, root))] = identity_type
    for folder, filenames in project_folders(root):
        config = _config_file(folder, filenames)
        if config is None or str(config) == main:
            continue
        identity_type, refusal = _load(folder, config)
        if refusal is None and _names_an_unset_variable(config):
            identity_type = _UNREADABLE
        sources[_readable_name(os.path.relpath(config, root))] = identity_type
    return DomainIdentity(sources, error)


def project_folders(root: Path) -> Iterator[tuple[Path, list[str]]]:
    """Yield *root* and each folder below it, with the names of its files.

    Leaves out a folder whose name starts with a dot and a virtual environment.
    """
    for current, folders, filenames in os.walk(root):
        folders[:] = sorted(
            name
            for name in folders
            if not name.startswith(".")
            and not os.path.exists(os.path.join(current, name, "pyvenv.cfg"))
        )
        yield Path(current), filenames


def _config_file(folder: Path, filenames: list[str]) -> Path | None:
    return next(
        (
            folder / name
            for name in _CONFIG_FILENAMES
            if name in filenames
            # The loader passes over a link to a missing file.
            and (folder / name).exists()
            and _configures_protean(folder / name)
        ),
        None,
    )


def _configures_protean(path: Path) -> bool:
    """Tell whether *path* is a Protean config file.

    A ``pyproject.toml`` is one when it has a ``[tool.protean]`` section. A file that
    may hold that section also counts: one that cannot be opened, one that does not
    parse and names the section, and one that holds the text ``protean`` and a
    ``tool`` value that is not a table.
    """
    if path.name != "pyproject.toml":
        return True
    try:
        content = path.read_bytes()
    except OSError:
        return True
    if b"protean" not in content:
        return False
    try:
        tool = tomllib.loads(content.decode()).get("tool", {})
    except ValueError:
        # Covers text that is not UTF-8, a syntax error, and a number too long
        # for Python to read.
        return _SECTION_HEADER.search(content) is not None
    return not isinstance(tool, dict) or "protean" in tool


def _load(folder: Path, config: Path) -> tuple[str, str | None]:
    """Return the identity type that *config* sets, and the loader's message when it refuses the file."""
    try:
        identity_type = Config2.load_from_path(str(folder))["identity_type"]
    except (ConfigurationError, OSError, ValueError) as exc:
        return _UNREADABLE, f"{config.name}: {exc}"
    if not isinstance(identity_type, str) or identity_type not in _IDENTITY_TYPES:
        return _UNREADABLE, (
            f"{config.name}: `identity_type` is `{identity_type}`. "
            "Use `string`, `integer` or `uuid`."
        )
    return identity_type, None


def _names_an_unset_variable(config: Path) -> bool:
    """Tell whether a setting outside the tables of *config* names an unset variable.

    The loader drops a setting it does not know before it reads the variables.
    """
    with config.open("rb") as file:
        settings = tomllib.load(file)
    if config.name == "pyproject.toml":
        settings = settings["tool"]["protean"]
    try:
        Config2._load_env_vars(
            {
                name: value
                for name, value in settings.items()
                if not isinstance(value, dict)
            }
        )
    except ConfigurationError:
        return True
    return False


def _readable_name(path: str) -> str:
    """Return *path* as text that mypy can write to its cache, whatever bytes name it."""
    return path.encode("utf-8", "backslashreplace").decode()

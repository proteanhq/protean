"""Read the identity type of a project's domains for the mypy plugin."""

import os
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from protean.domain.config import _CONFIG_FILENAMES, Config2, _find_config_file
from protean.exceptions import ConfigurationError
from protean.utils import IdentityType

# Stands for the identity type of a config file the loader refuses.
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

    The file of *root* is the one ``Domain`` reads from there, so it can sit in one
    of the two folders above.
    """
    sources: dict[str, str] = {}
    error = None
    main = _find_config_file(str(root))
    if main is not None and _configures_protean(Path(main)):
        identity_type, error = _load(root, Path(main))
        sources[os.path.relpath(main, root)] = identity_type
    for folder, filenames in project_folders(root):
        config = _config_file(folder, filenames)
        if config is None or str(config) == main:
            continue
        sources[os.path.relpath(config, root)], _ = _load(folder, config)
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
            if name in filenames and _configures_protean(folder / name)
        ),
        None,
    )


def _configures_protean(path: Path) -> bool:
    """Tell whether *path* is a Protean config file.

    A ``pyproject.toml`` is one when it has a ``[tool.protean]`` section, or when
    it does not parse and names that section.
    """
    if path.name != "pyproject.toml":
        return True
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    if "protean" not in text:
        return False
    try:
        tool = tomllib.loads(text).get("tool", {})
    except tomllib.TOMLDecodeError:
        return "tool.protean" in text
    return not isinstance(tool, dict) or "protean" in tool


def _load(folder: Path, config: Path) -> tuple[str, str | None]:
    """Return the identity type that *config* sets, and the loader's message when it refuses the file."""
    try:
        identity_type = Config2.load_from_path(str(folder))["identity_type"]
    except (ConfigurationError, tomllib.TOMLDecodeError, OSError, ValueError) as exc:
        return _UNREADABLE, f"{config.name}: {exc}"
    if identity_type not in {member.value for member in IdentityType}:
        return _UNREADABLE, (
            f"{config.name}: `identity_type` is `{identity_type}`. "
            "Use `string`, `integer` or `uuid`."
        )
    return identity_type, None

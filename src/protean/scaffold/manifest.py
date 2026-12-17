"""Project manifest that records a generated project's shape, derived from its code."""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

__all__ = [
    "MANIFEST_VERSION",
    "ManifestDriftResult",
    "ManifestDriftStatus",
    "ManifestFieldDivergence",
    "ProjectLayout",
    "ProjectManifest",
    "check_manifest_drift",
    "load_stored_manifest",
    "reconcile_manifest",
    "write_manifest",
]

MANIFEST_VERSION = "1.0"
"""Schema version of the stored manifest, raised when its JSON shape changes."""

_MANIFEST_FILENAME = "project.json"
_DEFAULT_PROTEAN_DIR = ".protean"
_DOMAIN_FILENAME = "domain.py"
_CONFIG_FILENAME = "domain.toml"


def _require_str(data: dict[str, Any], key: str, context: str) -> str:
    """Return ``data[key]``, or raise ``ValueError`` when it is missing or not a string.

    A ``null``, a number or a nested object raises, so a malformed manifest never
    passes through ``str()`` as a valid-looking string.
    """
    if key not in data:
        raise ValueError(f"{context} is missing required field {key!r}")
    value = data[key]
    if not isinstance(value, str):
        raise ValueError(
            f"{context} field {key!r} must be a string, got {type(value).__name__}"
        )
    return value


@dataclass(frozen=True)
class ProjectLayout:
    """Paths of the canonical project layout (ADR-0030), relative to the project root.

    The paths use POSIX form, so the stored JSON is the same on every operating
    system.
    """

    composition_root: str
    """``src/<package>/domain.py``, the module that builds the ``Domain``."""

    config_file: str
    """``src/<package>/domain.toml``, the domain config beside the composition root."""

    tests_dir: str
    """``tests``, the test tree beside ``src/``."""

    def to_dict(self) -> dict[str, str]:
        """Return the layout as a JSON-serialisable dict."""
        return {
            "composition_root": self.composition_root,
            "config_file": self.config_file,
            "tests_dir": self.tests_dir,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectLayout:
        """Build a layout from its :meth:`to_dict` form.

        Raises:
            ValueError: ``data`` is not a dict, or a field is missing or not a
                string.
        """
        if not isinstance(data, dict):
            raise ValueError(f"'layout' must be an object, got {type(data).__name__}")
        return cls(
            composition_root=_require_str(data, "composition_root", "layout"),
            config_file=_require_str(data, "config_file", "layout"),
            tests_dir=_require_str(data, "tests_dir", "layout"),
        )


@dataclass(frozen=True)
class ProjectManifest:
    """Record of a generated project's shape, stored in ``.protean/project.json``.

    ``domain_name`` is ``None`` when the composition root gives no string-literal
    name. A computed or aliased name gives ``None``.
    """

    manifest_version: str
    package_name: str
    domain_name: str | None
    layout: ProjectLayout

    def to_dict(self) -> dict[str, Any]:
        """Return the manifest as a JSON-serialisable dict."""
        return {
            "manifest_version": self.manifest_version,
            "package_name": self.package_name,
            "domain_name": self.domain_name,
            "layout": self.layout.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectManifest:
        """Build a manifest from its :meth:`to_dict` form.

        Raises:
            ValueError: ``data`` is not a mapping, a field is missing, or a field
                has the wrong type.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"A serialized ProjectManifest must be a mapping, "
                f"got {type(data).__name__}"
            )
        if "domain_name" not in data:
            raise ValueError("manifest is missing required field 'domain_name'")
        raw_domain = data["domain_name"]
        if raw_domain is not None and not isinstance(raw_domain, str):
            raise ValueError(
                f"manifest field 'domain_name' must be a string or null, "
                f"got {type(raw_domain).__name__}"
            )
        if "layout" not in data:
            raise ValueError("manifest is missing required field 'layout'")
        return cls(
            manifest_version=_require_str(data, "manifest_version", "manifest"),
            package_name=_require_str(data, "package_name", "manifest"),
            domain_name=raw_domain,
            layout=ProjectLayout.from_dict(data["layout"]),
        )


class ManifestDriftStatus(StrEnum):
    """Outcome of a manifest drift check."""

    MATCH = "match"
    """The stored manifest matches what is recomputed from disk."""

    DRIFTED = "drifted"
    """The stored manifest disagrees with disk on one or more fields."""

    NO_MANIFEST = "no_manifest"
    """No ``project.json`` was found in the given directory."""


@dataclass(frozen=True)
class ManifestFieldDivergence:
    """One field where the stored manifest disagrees with disk."""

    field: str
    """Dotted field name, such as ``package_name`` or ``layout.composition_root``."""

    stored: str | None
    """Value in the stored manifest."""

    recomputed: str | None
    """Value recomputed from disk, which takes precedence over the stored value."""


@dataclass(frozen=True)
class ManifestDriftResult:
    """Outcome of :func:`check_manifest_drift`."""

    status: ManifestDriftStatus
    """Overall outcome of the drift check."""

    divergences: tuple[ManifestFieldDivergence, ...]
    """Fields that differ, empty unless ``status`` is ``DRIFTED``."""

    manifest_file: Path | None
    """Absolute path to the stored manifest, or ``None`` when absent."""


def _resolve_package_name(project_root: Path) -> str:
    """Return the one ``src/*/`` package that holds ``domain.py``.

    A project has exactly one composition root under the canonical project layout
    (ADR-0030). Raises ``ValueError`` when no package or more than one package
    holds ``domain.py``.
    """
    src_dir = project_root / "src"
    candidates = sorted(
        path.parent.name
        for path in src_dir.glob(f"*/{_DOMAIN_FILENAME}")
        if path.is_file()
    )
    if not candidates:
        raise ValueError(
            f"No composition root found: expected exactly one "
            f"src/*/{_DOMAIN_FILENAME} under {project_root}"
        )
    if len(candidates) > 1:
        raise ValueError(
            f"Ambiguous composition root: found src/*/{_DOMAIN_FILENAME} in "
            f"multiple packages {candidates} under {project_root}; ADR-0030 "
            "fixes exactly one composition root per project"
        )
    return candidates[0]


def _derive_domain_name(domain_file: Path) -> str | None:
    """Return the string-literal ``name=`` of a module-level ``Domain(...)`` assignment.

    The function reads module-level assignments in source order and returns the
    first literal name. In the canonical project layout (ADR-0030), the
    composition root is at module level. The function skips a ``Domain(...)``
    call inside a function or class body. Returns ``None`` when no assignment
    carries a literal name, or when the file cannot be read or parsed. It never
    raises, so an unusual composition root leaves the name unknown and the
    reconcile still completes.
    """
    try:
        source = domain_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    for statement in tree.body:
        name = _domain_call_name(statement)
        if name is not None:
            return name
    return None


def _domain_call_name(statement: ast.stmt) -> str | None:
    """Return the string-literal ``name`` of an ``x = Domain(...)`` assignment, or ``None``."""
    if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
        return None
    node = statement.value
    if not isinstance(node, ast.Call) or _called_name(node.func) != "Domain":
        return None
    for keyword in node.keywords:
        if keyword.arg != "name":
            continue
        value = keyword.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return value.value
    return None


def _called_name(func: ast.expr) -> str | None:
    """Return the bare name a call targets: ``Domain`` for ``Domain`` and ``x.Domain``."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def reconcile_manifest(project_root: Path | str) -> ProjectManifest:
    """Recompute the manifest from the project on disk.

    ``package_name`` comes from the one ``src/*/`` package that holds
    ``domain.py``. ``domain_name`` comes from the ``Domain(name=...)`` literal in
    that file. ``layout`` holds the paths of the canonical project layout
    (ADR-0030) under that package.

    Raises:
        ValueError: No composition root or more than one exists.
    """
    root = Path(project_root)
    package_name = _resolve_package_name(root)
    package_dir = Path("src") / package_name
    domain_file = root / package_dir / _DOMAIN_FILENAME
    layout = ProjectLayout(
        composition_root=(package_dir / _DOMAIN_FILENAME).as_posix(),
        config_file=(package_dir / _CONFIG_FILENAME).as_posix(),
        tests_dir=Path("tests").as_posix(),
    )
    return ProjectManifest(
        manifest_version=MANIFEST_VERSION,
        package_name=package_name,
        domain_name=_derive_domain_name(domain_file),
        layout=layout,
    )


def write_manifest(project_root: Path | str) -> Path:
    """Recompute the manifest and write it to ``.protean/project.json``.

    Creates ``.protean/`` when it is missing. The JSON has sorted keys and a
    trailing newline. An existing ``config.toml`` or ``ir.json`` in ``.protean/``
    stays unchanged.

    Returns:
        Absolute path of the written file.
    """
    root = Path(project_root)
    manifest = reconcile_manifest(root)
    protean_dir = root / _DEFAULT_PROTEAN_DIR
    protean_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = protean_dir / _MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path.resolve()


def load_stored_manifest(
    protean_dir: Path | str,
) -> tuple[ProjectManifest, Path] | None:
    """Load ``project.json`` from *protean_dir*.

    Returns:
        The manifest and the file path, or ``None`` when the file does not exist.

    Raises:
        ValueError: The file cannot be read, holds invalid JSON, or lacks the
            manifest shape.
    """
    manifest_path = Path(protean_dir) / _MANIFEST_FILENAME
    if not manifest_path.exists():
        return None
    try:
        content = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Could not read {manifest_path}: {exc}") from exc
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {manifest_path}: {exc}") from exc
    try:
        return ProjectManifest.from_dict(data), manifest_path
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Malformed manifest in {manifest_path}: {exc}") from exc


def check_manifest_drift(
    project_root: Path | str,
    protean_dir: str = _DEFAULT_PROTEAN_DIR,
) -> ManifestDriftResult:
    """Compare ``<project_root>/<protean_dir>/project.json`` with the manifest on disk.

    The check recomputes the manifest and compares every field, including
    ``manifest_version``, so a manifest from an older schema reads as drift. The
    recomputed values take precedence. A hand-edited manifest that disagrees with
    disk reads as drift too. The check changes no files.

    Returns:
        Status ``NO_MANIFEST`` when no stored file exists and ``MATCH`` when every
        field agrees. Otherwise status ``DRIFTED`` with the differing fields.
    """
    root = Path(project_root)
    stored = load_stored_manifest(root / protean_dir)
    if stored is None:
        return ManifestDriftResult(
            status=ManifestDriftStatus.NO_MANIFEST,
            divergences=(),
            manifest_file=None,
        )

    stored_manifest, manifest_path = stored
    recomputed = reconcile_manifest(root)

    fields: list[tuple[str, str | None, str | None]] = [
        (
            "manifest_version",
            stored_manifest.manifest_version,
            recomputed.manifest_version,
        ),
        ("package_name", stored_manifest.package_name, recomputed.package_name),
        ("domain_name", stored_manifest.domain_name, recomputed.domain_name),
        (
            "layout.composition_root",
            stored_manifest.layout.composition_root,
            recomputed.layout.composition_root,
        ),
        (
            "layout.config_file",
            stored_manifest.layout.config_file,
            recomputed.layout.config_file,
        ),
        (
            "layout.tests_dir",
            stored_manifest.layout.tests_dir,
            recomputed.layout.tests_dir,
        ),
    ]
    divergences = tuple(
        ManifestFieldDivergence(field=name, stored=stored_val, recomputed=disk_val)
        for name, stored_val, disk_val in fields
        if stored_val != disk_val
    )

    status = (
        ManifestDriftStatus.MATCH if not divergences else ManifestDriftStatus.DRIFTED
    )
    return ManifestDriftResult(
        status=status,
        divergences=divergences,
        manifest_file=manifest_path.resolve(),
    )

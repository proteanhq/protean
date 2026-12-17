"""Render the dx pack skills into the Claude Code plugin tree committed in the repo.

The marketplace serves the plugin from the repo, so the tree is committed. A drift
test in ``tests/dx/`` and ``protean dx build-plugin --check`` compare the committed
tree with a fresh render. ``.bumpversion.toml`` moves the plugin version on each
release, as it moves the version in ``server.json``.
"""

from __future__ import annotations

import fnmatch
import json
import os
from collections.abc import Iterator
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from protean.dx.pack import REFERENCES_DIR, SKILLS_DIR, iter_skills, pack_files

__all__ = [
    "MARKETPLACE_NAME",
    "MARKETPLACE_PATH",
    "PLUGIN_MANIFEST_PATH",
    "PLUGIN_NAME",
    "PLUGIN_REFERENCES_ROOT",
    "PLUGIN_ROOT",
    "PLUGIN_SKILLS_ROOT",
    "PLUGIN_SOURCE",
    "marketplace_manifest",
    "plugin_drift",
    "plugin_manifest",
    "render_plugin_files",
    "write_plugin",
]

# The existing marketplace already uses the name ``proteanhq``.
MARKETPLACE_NAME = "proteanhq"
PLUGIN_NAME = "protean"
PLUGIN_SOURCE = "./plugins/protean"

# Paths are repo-relative and use POSIX separators.
MARKETPLACE_PATH = ".claude-plugin/marketplace.json"
PLUGIN_ROOT = "plugins/protean"
PLUGIN_MANIFEST_PATH = f"{PLUGIN_ROOT}/.claude-plugin/plugin.json"
PLUGIN_SKILLS_ROOT = f"{PLUGIN_ROOT}/skills"
PLUGIN_REFERENCES_ROOT = f"{PLUGIN_ROOT}/{REFERENCES_DIR}"

# The pack carries this marker so it ships as package data. The plugin drops it,
# apart from the ones in a test scaffold, where it marks the project package
# ``myapp`` that the generate-test-scaffold skill teaches.
_PACKAGE_MARKER = "__init__.py"
_SCAFFOLD_FILES = "generate-test-scaffold/assets/scaffold_*/myapp/__init__.py"

# Python writes this cache beside a pack asset that someone imports by hand. It is
# local build output, so the render and the scan of the committed tree skip it.
_BYTECODE_CACHE = "__pycache__"

# The plugin ships skills only, with no commands, agents or hooks. The ``.mcp.json``
# renderer owns the MCP registration.
_MARKETPLACE_DESCRIPTION = "Official plugins for the Protean DDD framework"
_PLUGIN_DESCRIPTION = (
    "Teaching skills for the Protean DDD framework, matched to the installed "
    "framework version."
)

_OWNER = {"name": "Protean HQ", "email": "hello@proteanhq.com"}
_AUTHOR = {"name": "Protean HQ", "url": "https://proteanhq.com"}


def marketplace_manifest() -> dict[str, Any]:
    """Return the content of ``.claude-plugin/marketplace.json``.

    The shape matches the marketplace manifest Claude Code already reads for
    ``proteanhq``. The plugin therefore installs without a schema change.
    """
    return {
        "name": MARKETPLACE_NAME,
        "owner": dict(_OWNER),
        "metadata": {"description": _MARKETPLACE_DESCRIPTION},
        "plugins": [
            {
                "name": PLUGIN_NAME,
                "source": PLUGIN_SOURCE,
                "description": _PLUGIN_DESCRIPTION,
            }
        ],
    }


def plugin_manifest(version: str) -> dict[str, Any]:
    """Return the content of ``plugin.json``, stamped with the framework *version*.

    The version tells a consumer which framework release the skills describe.
    """
    return {
        "name": PLUGIN_NAME,
        "description": _PLUGIN_DESCRIPTION,
        "version": version,
        "author": dict(_AUTHOR),
        "license": "Apache-2.0",
    }


def _dump_json(data: dict[str, Any]) -> bytes:
    """Serialize a manifest to the exact bytes of the committed file."""
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _iter_pack_files(root: Traversable) -> Iterator[tuple[str, bytes]]:
    for child in sorted(root.iterdir(), key=lambda entry: entry.name):
        if child.is_dir():
            if child.name == _BYTECODE_CACHE:
                continue
            for relative, data in _iter_pack_files(child):
                yield f"{child.name}/{relative}", data
        else:
            yield child.name, child.read_bytes()


def _ships(path: str) -> bool:
    """Return whether the plugin carries the pack file at ``path``."""
    return path.rsplit("/", 1)[-1] != _PACKAGE_MARKER or fnmatch.fnmatchcase(
        path, _SCAFFOLD_FILES
    )


def render_plugin_files(version: str) -> dict[str, bytes]:
    """Render the plugin tree for *version* as repo-relative POSIX paths to bytes.

    The skills link into the pack references, so a plugin without them has dead
    links. The render copies each file byte for byte
    in sorted order, so one version always gives the same mapping.
    """
    files: dict[str, bytes] = {
        MARKETPLACE_PATH: _dump_json(marketplace_manifest()),
        PLUGIN_MANIFEST_PATH: _dump_json(plugin_manifest(version)),
    }
    root = pack_files()
    skills_root = root / SKILLS_DIR
    for name in iter_skills():
        for relative, data in _iter_pack_files(skills_root / name):
            if _ships(f"{name}/{relative}"):
                files[f"{PLUGIN_SKILLS_ROOT}/{name}/{relative}"] = data
    for relative, data in _iter_pack_files(root / REFERENCES_DIR):
        if _ships(f"{REFERENCES_DIR}/{relative}"):
            files[f"{PLUGIN_REFERENCES_ROOT}/{relative}"] = data
    return files


def _committed_paths(root: Path) -> set[str]:
    """Return the repo-relative POSIX paths of the committed plugin files."""
    paths: set[str] = set()
    if (root / MARKETPLACE_PATH).is_file():
        paths.add(MARKETPLACE_PATH)
    plugin_root = root / PLUGIN_ROOT
    if plugin_root.is_dir():
        for path in plugin_root.rglob("*"):
            if (
                path.is_file()
                and _BYTECODE_CACHE not in path.relative_to(plugin_root).parts
            ):
                paths.add(path.relative_to(root).as_posix())
    return paths


def plugin_drift(root: Path, version: str) -> list[str]:
    """Return the sorted drift between the committed tree under *root* and a render.

    A ``missing`` line names a rendered file the tree lacks. A ``stale`` line names
    a file whose bytes differ. An ``extra`` line names a file the render no longer
    produces. An empty list means the tree matches the render
    byte for byte. Writes nothing.
    """
    rendered = render_plugin_files(version)
    drift: list[str] = []
    for relative, data in rendered.items():
        target = root / relative
        if not target.is_file():
            drift.append(f"missing {relative}")
        elif target.read_bytes() != data:
            drift.append(f"stale {relative}")
    drift.extend(
        f"extra {relative}" for relative in _committed_paths(root) - set(rendered)
    )
    return sorted(drift)


def write_plugin(root: Path, version: str) -> None:
    """Write the rendered plugin tree under *root*, so that it matches the render.

    Writes raw bytes, which bypass newline translation. Deletes each file the render
    no longer produces, then removes the directories left empty. Leaves files under
    a ``__pycache__`` directory in place, together with the directories that hold
    them, so a dropped skill that holds a bytecode cache keeps its directory.
    """
    rendered = render_plugin_files(version)
    for relative, data in rendered.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for relative in _committed_paths(root) - set(rendered):
        (root / relative).unlink()
    _prune_empty_dirs(root / PLUGIN_ROOT)


def _prune_empty_dirs(root: Path) -> None:
    if not root.is_dir():
        return
    # os.walk yields a parent's dirnames before this loop removes the children
    # in them, so that list is stale. Read the directory itself at visit time.
    for dirpath, _, _ in os.walk(root, topdown=False):
        directory = Path(dirpath)
        if not any(directory.iterdir()):
            directory.rmdir()

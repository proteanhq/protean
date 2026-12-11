"""Environment and domain discovery for running ``protean`` in a produced project.

Each ``protean`` command the harness runs takes its environment from this
module. The commands that name a domain take it from here too. The outer shell
then has no effect on a result.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

__all__ = [
    "STRIPPED_ENV_VARS",
    "discover_domain_arg",
    "discover_import_package",
    "stripped_env",
]

# The scaffold tests in `tests/support/project_tests.py` strip VIRTUAL_ENV,
# PROTEAN_ENV and PROTEAN_DEBUG too. A leaked VIRTUAL_ENV selects a different
# source tree than sys.executable. A PROTEAN_ENV or PROTEAN_DEBUG value
# exported in the parent shell would leak into the run. The CLI reads
# PROTEAN_DOMAIN in place of the `-d` argument. The CLI reads DOMAIN_ROOT_PATH
# as a Domain root.
STRIPPED_ENV_VARS = (
    "VIRTUAL_ENV",
    "PROTEAN_ENV",
    "PROTEAN_DEBUG",
    "PROTEAN_DOMAIN",
    "DOMAIN_ROOT_PATH",
)


def stripped_env() -> dict[str, str]:
    """Return the parent environment without :data:`STRIPPED_ENV_VARS`."""
    return {
        key: value for key, value in os.environ.items() if key not in STRIPPED_ENV_VARS
    }


def discover_domain_arg(root: Path) -> str | None:
    """Return the ``-d`` value a protean command needs for the project at *root*.

    A single ``src/<pkg>/domain.py`` gets its path. When that file does not
    import, the CLI reports its own import error. Every other layout gets
    ``None``. The default discovery finds a root ``domain.py``. The command
    reports a missing domain itself.
    """
    if (root / "domain.py").is_file():
        return None
    candidates = (
        sorted((root / "src").glob("*/domain.py")) if (root / "src").is_dir() else []
    )
    if len(candidates) != 1:
        return None
    package = candidates[0].parent.name
    return f"src/{package}/domain.py"


def discover_import_package(root: Path) -> str:
    """Return the import package of the project at *root*.

    The scorer reads an aggregate's bounded context as the first module segment
    after this package. The module name alone cannot show where the package
    ends: ``order.aggregate`` reads the same as package ``order`` or as context
    ``order`` with no package. A ``src/<pkg>/domain.py`` project imports as
    ``<pkg>``. A root ``domain.py`` project puts the root on the import path.
    Its top-level directories are then modules. This function returns ``""``
    for every other layout. The harness runs a protean command only over the
    layouts :func:`discover_domain_arg` reads.
    """
    domain_arg = discover_domain_arg(root)
    if domain_arg is None:
        return ""
    return PurePosixPath(domain_arg).parent.name

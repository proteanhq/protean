"""Load the skill pack's example domains in the test process."""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path

from protean import dx
from tests.docs.support import close_examples

SKILLS_ROOT = Path(str(dx.pack_files())) / dx.SKILLS_DIR


def discover_assets(skills_root: Path = SKILLS_ROOT) -> list[Path]:
    """Return every example domain file under ``skills_root``, sorted.

    An example is a ``domain.py`` at any depth under a skill's ``assets/``.
    The test scaffolds of ``generate-test-scaffold`` are pytest projects and
    are left out.
    """
    return sorted(
        path
        for path in skills_root.glob("*/assets/**/domain.py")
        if not _is_scaffold(path.relative_to(skills_root))
    )


def _is_scaffold(relative: Path) -> bool:
    return relative.parts[0] == "generate-test-scaffold" and relative.parts[
        2
    ].startswith("scaffold_")


def module_name_for(path: Path, skills_root: Path = SKILLS_ROOT) -> str:
    """Return the ``sys.modules`` name for the asset file at ``path``.

    ``aggregate/assets/aggregate_basic/domain.py`` under ``skills_root``
    becomes ``dx_asset_aggregate_assets_aggregate_basic_domain``. A hyphenated
    skill name also gives a valid, unique module name.
    """
    relative = path.relative_to(skills_root).as_posix()
    return "dx_asset_" + re.sub(r"[^0-9A-Za-z_]", "_", relative.removesuffix(".py"))


def load_asset(path: Path, skills_root: Path = SKILLS_ROOT) -> types.ModuleType:
    """Load the asset file at ``path`` and return its module.

    The module enters ``sys.modules`` before it runs, so the folder traversal
    of the asset's own ``init()`` finds the file there and does not run it
    again. Its ``__name__`` is never ``"__main__"``, so the demo block does not
    run. The loader calls no ``init()``. The autouse fixture in
    ``tests/dx/conftest.py`` closes the asset's domains and removes its modules
    after the test. Load each path once per test: a second load fails at the
    asset's ``init()``, because the first load's domain still holds the folder.

    Raises:
        FileNotFoundError: No file lies at ``path``.
    """
    if not path.is_file():
        raise FileNotFoundError(f"no skill asset at {path}")

    before = set(sys.modules)
    name = module_name_for(path, skills_root)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    _loaded_names.add(name)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        # Do not leave a half-run module or a live domain behind for the next
        # load to find.
        close_added_assets(before)
        raise
    return module


# The names ``load_asset`` gave its modules. A module loaded from a folder
# outside ``SKILLS_ROOT``, such as a test's ``tmp_path``, is an asset too.
_loaded_names: set[str] = set()


def added_asset_modules(before: set[str]) -> dict[str, types.ModuleType]:
    """Return the asset modules that entered ``sys.modules`` after ``before``, by name.

    An asset module is one that :func:`load_asset` loaded, or one whose file
    lies under ``SKILLS_ROOT``, such as a domain file that
    ``extract_bounded_context_after/app.py`` loads by path.
    """
    modules = {}
    for name, module in list(sys.modules.items()):
        if name in before:
            continue
        file = getattr(module, "__file__", None)
        if name in _loaded_names or (
            isinstance(file, str) and Path(file).resolve().is_relative_to(SKILLS_ROOT)
        ):
            modules[name] = module
    return modules


def close_added_assets(before: set[str]) -> None:
    """Close the domains of the asset modules added after ``before``, and remove them."""
    close_examples(added_asset_modules(before))

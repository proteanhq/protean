"""Find and import the Protean domain of an application from a path or a module."""

import ast
import glob
import importlib.util
import logging
import os
import re
import sys
import traceback
from pathlib import Path
from types import ModuleType

from protean import Domain
from protean.exceptions import NoDomainException

logger = logging.getLogger(__name__)


def find_domain_in_module(module: ModuleType) -> Domain:
    """Return the Protean domain in *module*.

    The function returns the attribute ``domain`` or ``subdomain`` when it is a
    ``Domain``. Otherwise it returns the only ``Domain`` instance in the module.

    Raises:
        NoDomainException: When the module holds more than one ``Domain`` instance,
            or none.
    """
    for attr_name in ("domain", "subdomain"):
        domain = getattr(module, attr_name, None)

        if isinstance(domain, Domain):
            return domain

    matches = [v for v in module.__dict__.values() if isinstance(v, Domain)]

    if len(matches) == 1:
        return matches[0]
    elif len(matches) > 1:
        raise NoDomainException(
            "Detected multiple Protean domains in module"
            f" {module.__name__!r}. Use 'PROTEAN_DOMAIN={module.__name__}:name'"
            f" to specify the correct one."
        )

    raise NoDomainException(
        "Failed to find Protean domain in module"
        f" {module.__name__!r}. Use 'PROTEAN_DOMAIN={module.__name__}:name'"
        " to specify one."
    )


def _domain_from_attribute(module: ModuleType, name: str) -> object:
    """Return the attribute *name* of *module*."""
    try:
        return getattr(module, name)
    except AttributeError as e:
        raise NoDomainException(
            f"Failed to find attribute {name!r} in {module.__name__!r}."
        ) from e


def _domain_from_call(
    module: ModuleType, function_name: str, args: list[ast.expr], domain_name: str
) -> object:
    """Call the function *function_name* of *module* and return its result.

    Only a call without arguments is supported.

    Raises:
        NoDomainException: When the call passes *args*, when *module* has no
            *function_name*, or when it is not callable.
    """
    if args:
        raise NoDomainException(
            f"Function calls with arguments are not supported: {domain_name!r}."
        )
    try:
        domain_function = getattr(module, function_name)
        if callable(domain_function):
            return domain_function()
        raise NoDomainException(
            f"{function_name!r} is not callable in {module.__name__!r}."
        )
    except AttributeError as e:
        raise NoDomainException(
            f"Failed to find function {function_name!r} in {module.__name__!r}."
        ) from e


def find_domain_by_string(module: ModuleType, domain_name: str) -> Domain:
    """Return the domain that *domain_name* names in *module*.

    *domain_name* is an attribute name, or a call to a module function with no
    arguments. The function returns the attribute or the result of the call.

    Raises:
        NoDomainException: When *domain_name* is neither form, when the attribute or
            function is missing, or when the result is not a ``Domain``.
    """
    try:
        expr = ast.parse(domain_name.strip(), mode="eval").body
    except SyntaxError as e:
        raise NoDomainException(
            f"Failed to parse {domain_name!r} as an attribute name or function call."
        ) from e

    if isinstance(expr, ast.Name):
        domain = _domain_from_attribute(module, expr.id)
    elif isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
        domain = _domain_from_call(module, expr.func.id, expr.args, domain_name)
    else:
        raise NoDomainException(
            f"Failed to parse {domain_name!r} as an attribute name."
        )

    if not isinstance(domain, Domain):
        raise NoDomainException(
            f"A valid Protean domain was not obtained from '{module.__name__}:{domain_name}'."
        )

    return domain


_DOMAIN_FILENAMES = ("domain.py", "subdomain.py")


def _find_src_domain_file(directory: str) -> str | None:
    """Return the one `src/*/domain.py` or `src/*/subdomain.py` under *directory*.

    The function searches ``domain.py`` files first, and ``subdomain.py`` files only
    when there is no ``domain.py``. It returns None when nothing matches.

    Raises:
        NoDomainException: When more than one file of the same name matches. The
            message lists every match.
    """
    for filename in _DOMAIN_FILENAMES:
        # A broken symlink matches the glob but cannot be imported.
        matches = sorted(
            match
            for match in glob.glob(
                os.path.join(glob.escape(directory), "src", "*", filename)
            )
            if os.path.isfile(match)
        )
        if len(matches) == 1:
            return matches[0]
        if matches:
            listed = ", ".join(os.path.relpath(match, directory) for match in matches)
            raise NoDomainException(
                f"Found more than one domain under 'src': {listed}."
                " Pass --domain to choose one."
            )
    return None


def _find_domain_file(directory: str) -> str | None:
    for name in ("domain", "subdomain"):
        module_path = os.path.join(directory, name)
        if os.path.exists(os.path.join(module_path, "__init__.py")):
            return module_path
        if os.path.exists(module_path + ".py"):
            return module_path + ".py"
    return _find_src_domain_file(directory)


def prepare_import(path: str) -> str:
    """Return the module name to import for *path*.

    The function also puts the import root of *path* on ``sys.path``. When *path*
    resolves to the current directory, the function uses the domain module of that
    directory. It looks for the module in this order:

    1. A ``domain`` package or ``domain.py`` in the directory.
    2. A ``subdomain`` package or ``subdomain.py`` in the directory.
    3. The single ``src/*/domain.py``.
    4. The single ``src/*/subdomain.py``.

    A package counts only when it has an ``__init__.py``.

    Raises:
        NoDomainException: When more than one ``src/*/domain.py`` matches, or, with
            no ``src/*/domain.py``, more than one ``src/*/subdomain.py``.
    """
    path = os.path.realpath(path)

    if path == os.path.realpath("."):
        path = _find_domain_file(path) or path

    filename, ext = os.path.splitext(path)
    if ext == ".py":
        path = filename

    if os.path.basename(path) == "__init__":
        path = os.path.dirname(path)

    module_name = []

    while True:
        path, name = os.path.split(path)
        module_name.append(name)

        if not os.path.exists(os.path.join(path, "__init__.py")):
            break

    if sys.path[0] != path:
        sys.path.insert(0, path)

    return ".".join(module_name[::-1])


def locate_domain(
    module_name: str, domain_name: str | None, raise_if_not_found: bool = True
) -> Domain | None:
    """Import *module_name* and return its domain, or the one *domain_name* names.

    Returns:
        None when the module cannot be imported and *raise_if_not_found* is false.

    Raises:
        NoDomainException: When the import fails inside the module, when the module
            cannot be imported and *raise_if_not_found* is true, or when the module
            yields no domain.
    """
    __traceback_hide__ = True

    try:
        __import__(module_name)
    except ImportError as exc:
        # A traceback deeper than one frame means the ImportError came from inside
        # the imported module.
        tb = sys.exc_info()[2]
        if tb is not None and tb.tb_next:
            raise NoDomainException(
                f"While importing {module_name!r}, an ImportError was"
                f" raised:\n\n{traceback.format_exc()}"
            ) from exc
        elif raise_if_not_found:
            raise NoDomainException(f"Could not import {module_name!r}.") from exc
        else:
            return None

    module = sys.modules[module_name]

    if domain_name is None:
        return find_domain_in_module(module)
    else:
        return find_domain_by_string(module, domain_name)


def _import_target(domain_path: str | None) -> tuple[str, str | None] | None:
    """Return the module to import and the domain name in it, or None with no path.

    ``PROTEAN_DOMAIN`` comes before *domain_path*. The function also puts the import
    root of the path on ``sys.path``.
    """
    domain_import_path = os.environ.get("PROTEAN_DOMAIN") or domain_path
    if not domain_import_path:
        return None

    logger.debug("Deriving domain from %s...", domain_import_path)
    parts = re.split(r":(?![\\/])", domain_import_path, maxsplit=1)
    name = parts[1] if len(parts) > 1 else None
    return prepare_import(parts[0]), name


def _find_module_paths(domain_path: str) -> list[tuple[Path, Path]]:
    """Return each place of the domain's top-level name, with the module's path there.

    The module's path has no ``.py`` suffix. ``PROTEAN_DOMAIN`` comes before
    *domain_path*. A namespace package gives one pair per folder of its top-level
    name. A top-level module gives its file, suffix included, as both paths. The
    function imports no module, so it looks up only the top-level name and the
    module's path may not exist.

    A top-level package that is already loaded gives the folders in its ``__path__``.
    Otherwise the list leaves out a folder that the top-level package adds to its
    ``__path__`` when it runs, and the bytecode patch in ``protean.mcp.tools`` reads
    that folder after the package loads. Neither reads the ``__path__`` of a
    subpackage.

    The list is empty when both sources are empty, when the lookup raises, or when
    the top-level name has no source location.
    """
    try:
        target = _import_target(domain_path)
        if target is None:
            return []
        top_level, *rest = target[0].split(".")
        # The import system finds submodules through the ``__path__`` of a loaded
        # package. ``find_spec`` raises for a loaded package without a ``__spec__``,
        # which a ``.pth`` file can create.
        locations = getattr(sys.modules.get(top_level), "__path__", None)
        if locations is None:
            # ``find_spec`` imports the parent of a dotted name, so it gets only the
            # first part.
            spec = importlib.util.find_spec(top_level)
            if spec is None:
                return []
            locations = spec.submodule_search_locations
            if locations is None:
                if not (spec.has_location and spec.origin):
                    return []
                module_file = Path(spec.origin).resolve()
                return [(module_file, module_file)]
        folders = [Path(location).resolve() for location in locations]
        return [(folder, folder.joinpath(*rest)) for folder in folders]
    except Exception:
        # The import in ``derive_domain`` reports a bad path to the user. An error
        # that only this lookup meets appears in the debug log alone, and an
        # installed domain then loads from its bytecode cache.
        logger.debug("Found no module path for %s", domain_path, exc_info=True)
        return []


def _find_top_level_name(domain_path: str) -> str | None:
    """Return the first part of the module name that ``derive_domain`` would import.

    ``PROTEAN_DOMAIN`` comes before *domain_path*. The function imports no module,
    and the named module may not exist. It puts the import root of the path on
    ``sys.path``. It returns None when both sources are empty or when the lookup
    raises.
    """
    try:
        target = _import_target(domain_path)
    except Exception:
        # The import in ``derive_domain`` reports a bad path to the user.
        logger.debug("Found no module name for %s", domain_path, exc_info=True)
        return None
    return None if target is None else target[0].split(".")[0]


def derive_domain(domain_path: str | None = None) -> Domain | None:
    """Return the domain that ``PROTEAN_DOMAIN`` or *domain_path* names.

    The environment variable ``PROTEAN_DOMAIN`` comes first, then *domain_path* as
    given on the console. A domain path is one of:

    - A module in the current folder (``"hello"``)
    - A module in a sub folder (``"src/hello"``)
    - A module string (``"hello.web"``)
    - An instance (``"hello:app2"``)

    With no path, and with the path ``"."``, the function looks for the domain in this
    order:

    1. A ``domain`` package or ``domain.py`` in the current folder.
    2. A ``subdomain`` package or ``subdomain.py`` in the current folder.
    3. ``src/*/domain.py``.
    4. ``src/*/subdomain.py``.

    With no path and no match, the function imports a module named ``domain`` from the
    import path if there is one, and otherwise returns None.

    Raises:
        NoDomainException: When more than one ``src/*/domain.py`` matches, or, with
            no ``src/*/domain.py``, more than one ``src/*/subdomain.py``.
    """
    target = _import_target(domain_path)
    if target is None:
        return _derive_default_domain()

    import_name, name = target
    return locate_domain(import_name, name)


def _derive_default_domain() -> Domain | None:
    """Load the domain for the current folder when no path is given.

    Returns None when the folder has no ``domain`` or ``subdomain`` module, nothing
    matches under ``src/``, and no module named ``domain`` can be imported.
    """
    if _find_domain_file(".") is not None:
        # Resolve through "." so both forms import the same module name, even
        # when `src/<package>` is a symlink.
        return locate_domain(prepare_import("."), None)

    import_name = prepare_import("domain.py")
    return locate_domain(import_name, None, raise_if_not_found=False)

"""Shared helpers for the tests that check the ``docs_src`` examples."""

from __future__ import annotations

import ast
import importlib.util
import itertools
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import types
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NoReturn

import pytest
import structlog
import yaml
from structlog.testing import capture_logs
from structlog.typing import EventDict

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    current_domain,
    handle,
)
from protean.core.repository import BaseRepository
from protean.fields import String

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_SRC = REPO_ROOT / "docs_src"
DOCS = REPO_ROOT / "docs"

# The released migration guides document the decorators of their release, so
# their examples keep them. The examples of one release share a folder, so each
# is initialised with ``init(traverse=False)``, which imports no sibling file.
RELEASED_MIGRATION_FOLDERS = (
    "reference/migration/v0-15/",
    "reference/migration/v0-17/",
    "reference/migration/v0-18/",
)

# Seconds one child pytest run of an example may take before it is stopped.
EXAMPLE_TESTS_TIMEOUT = 120


def module_name_for(path: str) -> str:
    """Return the ``sys.modules`` name for an example path relative to ``docs_src``.

    ``guides/getting-started/hello/domain.py`` becomes
    ``docs_src_guides_getting_started_hello_domain``. A hyphenated folder or a
    numbered file name also gives a valid, unique module name.
    """
    stem = path.removesuffix(".py")
    return "docs_src_" + re.sub(r"[^0-9A-Za-z_]", "_", stem)


def load_example(path: str, root: Path = DOCS_SRC) -> types.ModuleType:
    """Load the example at ``path`` (relative to ``root``) and return its module.

    The module enters ``sys.modules`` under :func:`module_name_for` before it
    runs, so the folder traversal of a domain's ``init()`` finds the file there
    and does not run it again. Code that looks a class up by its module
    (pickling, ``fully_qualified_name``) finds it too. Its ``__name__`` is
    never ``"__main__"``, so the example's ``if __name__ == "__main__"`` demo
    block does not run.

    The example's own ``init()`` runs as it loads, and the loader calls no
    ``init()`` after it. A domain the example leaves uninitialised, such as one
    a FastAPI lifespan initialises, stays that way. The autouse fixture in
    ``tests/docs/conftest.py`` closes the example's domains and removes its
    modules after the test.

    ``test_docs_src_is_tested.py`` reads the string literal passed as ``path``
    to find out which examples a test loads, so pass a literal.

    Raises:
        FileNotFoundError: No file lies at ``path``.
    """
    filepath = root / path
    if not filepath.is_file():
        raise FileNotFoundError(f"no docs_src example at {path}")

    before = set(sys.modules)
    name = module_name_for(path)
    spec = importlib.util.spec_from_file_location(name, filepath)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    _loaded_names.add(name)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        # Do not leave a half-run module or a live domain behind for the next
        # load to find.
        close_added_examples(before)
        raise
    return module


# The names ``load_example`` gave its modules. A module loaded from a folder
# outside ``DOCS_SRC``, such as a test's ``tmp_path``, is an example too.
_loaded_names: set[str] = set()


def fail_repository_loads(
    monkeypatch: pytest.MonkeyPatch, repository: BaseRepository
) -> None:
    """Make ``get`` on the DAO class of ``repository`` raise ``ConnectionError``.

    ``repository_for()`` returns a new repository on each call, so the patch
    goes on the DAO class, and every repository that uses that class fails.
    """

    def get(self: object, identifier: object) -> NoReturn:
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(type(repository._dao), "get", get)


def latest_fact_event(domain: Domain, aggregate_cls: type, identifier: str) -> Any:
    """Return the last event in the fact stream of one aggregate."""
    stream = f"{aggregate_cls.meta_.stream_category}-fact-{identifier}"
    return domain.event_store.read(stream)[-1].to_domain_object()


def table_defaults(page: str, marker: str) -> dict[str, object]:
    """Map each option to its default in the first options table after ``marker``.

    ``page`` is a path under ``docs/``. The table has the columns name, type,
    default and description, and each default is a TOML value or ``None``.
    """
    text = (DOCS / page).read_text()
    assert text.count(marker) == 1, marker
    lines = text.split(marker)[1].splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith(("| Key ", "| Option "))
    )
    defaults: dict[str, object] = {}
    for row in itertools.takewhile(lambda x: x.startswith("|"), lines[start + 2 :]):
        name, _, default, _ = (
            cell.strip().strip("`") for cell in re.split(r"(?<!\\)\|", row)[1:-1]
        )
        defaults[name] = (
            None if default == "None" else tomllib.loads(f"value = {default}")["value"]
        )
    return defaults


def added_example_modules(before: set[str]) -> dict[str, types.ModuleType]:
    """Return the example modules that entered ``sys.modules`` after ``before``, by name.

    An example module is one that :func:`load_example` loaded, or one whose
    file lies under ``DOCS_SRC``, such as a domain file that an example's
    ``app.py`` loads by path or a ``docs_src`` package a test imports.
    """
    modules = {}
    for name, module in list(sys.modules.items()):
        if name in before:
            continue
        file = getattr(module, "__file__", None)
        if name in _loaded_names or (
            isinstance(file, str) and Path(file).resolve().is_relative_to(DOCS_SRC)
        ):
            modules[name] = module
    return modules


def bound_domains(modules: Sequence[types.ModuleType]) -> list[Domain]:
    """Return each ``Domain`` bound at module level in ``modules``, once each."""
    domains: dict[int, Domain] = {}
    for module in modules:
        for value in list(vars(module).values()):
            # ``type()`` and not ``isinstance()``: a proxy such as
            # ``current_domain`` reports the class of the domain it stands for.
            if Domain in type(value).__mro__:
                domains[id(value)] = value
    return list(domains.values())


def close_added_examples(before: set[str]) -> None:
    """Close the domains of the example modules added after ``before``, and remove them.

    The example modules are those :func:`added_example_modules` returns. A
    later load of the same example then builds a new module and a new domain,
    which can claim the folder the closed domain released.
    """
    close_examples(added_example_modules(before))


def close_examples(modules: dict[str, types.ModuleType]) -> None:
    """Close the domains ``modules`` bind, and remove the modules from ``sys.modules``."""
    for domain in bound_domains(list(modules.values())):
        domain.close()
    for name in modules:
        sys.modules.pop(name, None)


@contextmanager
def capture_logs_with_contextvars() -> Generator[list[EventDict], None, None]:
    """Capture structlog events with the bound context variables merged in.

    Yields the list of captured event dicts, like
    ``structlog.testing.capture_logs()``, and restores the configured
    processors on exit.
    """
    # ``capture_logs(processors=...)`` arrived after structlog 24.1.0, the
    # declared floor. ``capture_logs`` clears and refills the configured
    # processor list in place, so inserting into that same list puts
    # ``merge_contextvars`` ahead of the capture on every structlog version.
    with capture_logs() as logs:
        structlog.get_config()["processors"].insert(
            0, structlog.contextvars.merge_contextvars
        )
        yield logs


def domain_from_config(
    path: str, folder: Path, *, text: str | None = None, name: str = "Docs"
) -> Domain:
    """Return a ``Domain`` configured by the ``docs_src`` TOML file at ``path``.

    ``Config2.load_from_path`` reads the file from ``folder/domain.toml`` as a
    reader's project would, ``${VAR}`` substitution included. ``text``, when
    given, replaces the file's content, for a test that edits a value. The
    domain is not initialized, so no adapter is built.
    """
    filepath = DOCS_SRC / path
    if not filepath.is_file():
        raise FileNotFoundError(f"no docs_src file at {path}")
    content = filepath.read_text(encoding="utf-8") if text is None else text
    (folder / "domain.toml").write_text(content, encoding="utf-8")
    return Domain(root_path=str(folder), name=name)


def set_protean_env(monkeypatch: pytest.MonkeyPatch, env: str | None) -> None:
    """Set ``PROTEAN_ENV`` to ``env`` for the test, or unset it when ``env`` is None."""
    if env is None:
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
    else:
        monkeypatch.setenv("PROTEAN_ENV", env)


class _Account(Aggregate):
    name = String(required=True)


class _OpenAccount(Command):
    name = String(required=True)


class _AccountCommandHandler(CommandHandler):
    @handle(_OpenAccount)
    def open(self, command: _OpenAccount) -> str:
        account = _Account(name=command.name)
        current_domain.repository_for(_Account).add(account)
        return account.id


@contextmanager
def initialized(domain: Domain) -> Generator[Domain, None, None]:
    """Initialize an in-memory ``domain`` without traversal and yield it in its context.

    Fails before ``init()`` when the config names a provider other than the
    memory database, the memory cache, the memory event store or the inline
    broker. The domain is closed on exit, also when ``init()`` raises.
    """
    try:
        # A real provider left in the config would make init() reach its service.
        config = domain.config
        providers = {
            "databases": {db["provider"] for db in config["databases"].values()},
            "caches": {cache["provider"] for cache in config["caches"].values()},
            "brokers": {broker["provider"] for broker in config["brokers"].values()},
            "event_store": {config["event_store"]["provider"]},
        }
        # An explicit raise keeps the guard under `python -O`, which strips asserts.
        if providers != {
            "databases": {"memory"},
            "caches": {"memory"},
            "brokers": {"inline"},
            "event_store": {"memory"},
        }:
            raise AssertionError(
                f"the config names a provider that is not in memory: {providers}"
            )
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def assert_process_runs_the_handler(domain: Domain) -> None:
    """Assert that ``domain.process()`` runs a command handler before it returns.

    Registers an aggregate, a command and its handler in ``domain``, then
    initializes and closes the domain with :func:`initialized`.
    """
    domain.register(_Account)
    domain.register(_OpenAccount, part_of=_Account)
    domain.register(_AccountCommandHandler, part_of=_Account)
    with initialized(domain):
        account_id = domain.process(_OpenAccount(name="Alice"))

        # Async processing returns the command's position in the event store.
        assert isinstance(account_id, str), (
            f"process() returned {account_id!r} and not the handler's return value"
        )
        assert domain.repository_for(_Account).get(account_id).name == "Alice"


def run_example_tests(
    path: str,
    *,
    env: dict[str, str] | None = None,
    args: Sequence[str] = (),
    root: Path = DOCS_SRC,
) -> subprocess.CompletedProcess[str]:
    """Run the pytest tests in the example at ``path`` in a child process.

    The child runs in a fresh temporary folder. Files the tests write, such as
    a SQLite database, go there and not into the repo.

    ``PYTHONPATH`` holds ``root``, then the parent folder of every package under
    ``root``, then the parent's ``PYTHONPATH``, as in ``test_docs_src_runs.py``.
    An example can then import a ``docs_src`` package such as ``myapp`` by its
    folder name.

    The child reads an empty config file, because a reader's project would not
    have the repo's ``[tool.pytest.ini_options]`` (``--doctest-modules``,
    ``testpaths``, the warning filters). Inside the child, pytest still loads
    every ``conftest.py`` in the example's folder and the folders above it. Protean's
    pytest plugin loads through its ``pytest11`` entry point. The cache plugin
    is off, so the run writes no ``.pytest_cache`` folder next to the example.
    With ``PYTHONDONTWRITEBYTECODE`` set, it writes no ``__pycache__`` folder
    either. The empty config leaves out the repo's ``addopts`` too. The child
    therefore passes ``-p no:randomly`` itself, and the tests run in file order.

    The ``PYTEST_*`` variables and ``PROTEAN_ENV`` reach the child only through
    ``env``. A developer's shell settings then cannot change the result.

    ``test_docs_src_is_tested.py`` reads the string literal passed as ``path``,
    so pass a literal.

    Args:
        path: The example's path relative to ``root``, as in :func:`load_example`.
        root: The folder that holds the examples and the packages they import.
        env: Environment variables to add.
        args: pytest options to add after the file.

    Returns:
        The finished process with its output. The caller checks ``returncode``:
        pytest exits with 5 when it collects no tests.

    Raises:
        TimeoutError: The run took longer than ``EXAMPLE_TESTS_TIMEOUT`` seconds.
            The message holds the output the child wrote so far.
    """
    filepath = root / path
    if not filepath.is_file():
        raise FileNotFoundError(f"no docs_src example at {path}")

    package_parents = sorted(
        {str(folder.parent) for folder in package_dirs(root).values()}
    )
    pythonpath = [str(root), *package_parents]
    if os.environ.get("PYTHONPATH"):
        pythonpath.append(os.environ["PYTHONPATH"])
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_") and name != "PROTEAN_ENV"
    }
    child_env = {
        **inherited,
        "PYTHONPATH": os.pathsep.join(pythonpath),
        "PYTHONDONTWRITEBYTECODE": "1",
        **(env or {}),
    }
    with tempfile.TemporaryDirectory() as workdir:
        config = Path(workdir) / "pytest.ini"
        config.write_text("[pytest]\n", encoding="utf-8")
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(config),
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            str(filepath),
            *args,
        ]
        try:
            return subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                cwd=workdir,
                env=child_env,
                timeout=EXAMPLE_TESTS_TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            # pytest shows the exception message and not its attributes, so
            # the output the child wrote so far goes into the message.
            output = _text(exc.stdout) + _text(exc.stderr)
            raise TimeoutError(
                f"{path} ran longer than {EXAMPLE_TESTS_TIMEOUT}s. "
                f"Output so far:\n{output}"
            ) from exc


def _text(stream: str | bytes | None) -> str:
    if isinstance(stream, bytes):
        return stream.decode(errors="replace")
    return stream or ""


# The counts on pytest's last summary line: "3 passed, 1 skipped in 0.12s".
_SUMMARY_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b")


def outcome_counts(result: subprocess.CompletedProcess[str]) -> dict[str, int]:
    """Return the outcome counts from the summary line of a child pytest run.

    ``{"passed": 3, "skipped": 1}`` for a run that ended with
    ``3 passed, 1 skipped in 0.12s``. The count for ``error`` and ``errors``
    is reported as ``"errors"``. A run with no summary line gives ``{}``.
    """
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        return {}
    counts: dict[str, int] = {}
    for number, outcome in _SUMMARY_COUNT.findall(lines[-1]):
        key = "errors" if outcome.startswith("error") else outcome
        counts[key] = int(number)
    return counts


def package_dirs(root: Path) -> dict[str, Path]:
    """Map each package's folder name under ``root`` to its folder.

    A package is a folder with an ``__init__.py``. Code imports a ``docs_src``
    package by its folder name alone, so two packages with the same folder name
    would shadow each other. Such a pair raises ``ValueError``.
    """
    packages: dict[str, Path] = {}
    for init in sorted(root.rglob("__init__.py")):
        folder = init.parent
        if folder.name in packages:
            raise ValueError(
                f"two docs_src packages share the folder name {folder.name!r}: "
                f"{packages[folder.name].relative_to(root).as_posix()} and "
                f"{folder.relative_to(root).as_posix()}"
            )
        packages[folder.name] = folder
    return packages


def imported_package_files(
    tree: ast.AST, root: Path, packages: dict[str, Path]
) -> set[str]:
    """Return the package files under ``root`` that the imports in ``tree`` load.

    ``import shop`` loads only ``shop/__init__.py``. ``import shop.models``,
    ``from shop.models import Thing`` and ``from shop import models`` also load
    ``shop/models.py``, and ``import shop.orders.models`` loads
    ``shop/orders/models.py``. Paths are relative to ``root``.
    """
    loaded: set[str] = set()
    for name in _imported_names(tree):
        loaded |= _package_files_for(name, root, packages)
    return loaded


def _imported_names(tree: ast.AST) -> list[str]:
    """Return the dotted names the absolute imports in ``tree`` may load."""
    dotted: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            dotted.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            dotted.append(node.module)
            # ``from shop import models`` may name a module, not an attribute.
            dotted.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return dotted


def _package_files_for(name: str, root: Path, packages: dict[str, Path]) -> set[str]:
    """Return the package files under ``root`` that importing ``name`` may load."""
    package, _, rest = name.partition(".")
    folder = packages.get(package)
    if folder is None:
        return set()
    loaded = {(folder / "__init__.py").relative_to(root).as_posix()}
    # ``shop.orders.models`` may name a module in a plain subfolder.
    for part in rest.split(".") if rest else []:
        if (folder / f"{part}.py").is_file():
            loaded.add((folder / f"{part}.py").relative_to(root).as_posix())
            break
        folder = folder / part
        if not folder.is_dir():
            break
    return loaded


class _MkDocsLoader(yaml.SafeLoader): ...


# mkdocs.yml names Python callables with ``!!python/name:`` tags and reads
# environment variables with ``!ENV``, which ``SafeLoader`` refuses. The tests
# read only plain keys, so both tags load as None.
_MkDocsLoader.add_multi_constructor(
    "tag:yaml.org,2002:python/", lambda loader, suffix, node: None
)
_MkDocsLoader.add_constructor("!ENV", lambda loader, node: None)


def load_mkdocs_config() -> dict:
    """Return ``mkdocs.yml`` as a dict, with each ``!!python/`` and ``!ENV`` as None."""
    return yaml.load(
        (REPO_ROOT / "mkdocs.yml").read_text(encoding="utf-8"), Loader=_MkDocsLoader
    )

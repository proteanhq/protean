"""Helpers, service ports and connection URIs that tests share."""

import contextlib
import functools
import json
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock
from uuid import UUID

from protean.domain import Domain

SUPPORT_DOMAINS = (Path(__file__).parent / "support" / "domains").resolve()


def provider_adapter(domain: Domain, name: str = "default") -> Any:
    """Return the database adapter registered under ``name`` on ``domain``.

    Tests read or assign members such as ``_engine``, ``_metadata`` or
    ``dao_for`` on the adapter this function returns. If the domain changes how
    it holds its providers, only this function needs an edit.
    """
    return domain.databases[name]._adapter


class FrozenClock:
    """A :class:`protean.utils.Clock` that holds one fixed instant.

    Assign it to ``domain.clock`` to make deadline, lock and retry-backoff
    boundaries deterministic. Every ``now()`` returns the same instant until
    :meth:`advance` moves it forward. Tests set the clock through the same
    injection point as production code and never monkeypatch the module-level
    ``datetime``.
    """

    def __init__(self, instant: datetime) -> None:
        self._instant = instant

    def now(self) -> datetime:
        return self._instant

    def advance(self, delta: timedelta) -> None:
        self._instant += delta


# Service ports for Protean's Docker development environment. Other projects on
# the same machine use the default ports. These ports differ, so the two sets
# never clash. A port change also goes into these files,
# because a static config file cannot import a Python constant:
#   - docker-compose.yml
#   - .github/workflows/ci.yml
#   - tests/**/domain.toml
POSTGRES_PORT = 55432
MESSAGE_DB_PORT = 55433
REDIS_PORT = 56379
ELASTICSEARCH_PORT = 59200
MSSQL_PORT = 51433
MYSQL_PORT = 53306
MARIADB_PORT = 53307

POSTGRES_URI = f"postgresql://postgres:postgres@localhost:{POSTGRES_PORT}/postgres"
POSTGRES_PSYCOPG2_URI = (
    f"postgresql+psycopg2://postgres:postgres@localhost:{POSTGRES_PORT}/postgres"
)
MESSAGE_DB_URI = f"postgresql://message_store@localhost:{MESSAGE_DB_PORT}/message_store?sslmode=disable"
REDIS_URI = f"redis://localhost:{REDIS_PORT}"
MSSQL_URI = (
    f"mssql+pyodbc://sa:Protean123!@localhost:{MSSQL_PORT}/master"
    "?driver=ODBC+Driver+18+for+SQL+Server"
    "&TrustServerCertificate=yes&Encrypt=yes&MARS_Connection=yes"
)
MYSQL_URI = f"mysql+pymysql://root:protean@localhost:{MYSQL_PORT}/protean"
MARIADB_URI = f"mariadb+pymysql://root:protean@localhost:{MARIADB_PORT}/protean"
ELASTICSEARCH_URI: dict = {"hosts": [f"localhost:{ELASTICSEARCH_PORT}"]}


def reset_message_db() -> None:
    """Truncate the Message-DB store that every ``message_db`` test shares.

    All Message-DB tests use one Postgres ``message-db`` database. The whole
    process therefore shares the global ``$all`` stream tail and the per-stream
    version counters. This function calls the adapter's
    :func:`_truncate_message_store`, which clears both. A test that reads the
    ``$all`` tail then sees only its own writes.
    """
    # ``protean.adapters.event_store.message_db`` imports ``psycopg2`` and the
    # message-db client, optional dependencies present only in the Message-DB
    # test environment. A local import lets this module load without them. Only
    # ``message_db``-marked tests call this function.
    from protean.adapters.event_store.message_db import _truncate_message_store

    _truncate_message_store(MESSAGE_DB_URI)


def initialize_domain(name="Tests", root_path=None):
    """Initialize a Protean Domain with configuration from a file."""
    domain = Domain(name=name, root_path=root_path)

    # ``_initialize`` loads the default configuration for tests that skip
    # explicit domain setup.
    domain._initialize()

    return domain


# ``protean test select-adapters`` loads this module through
# ``tests/conformance/adapter_configs.py`` in an environment without the test
# dependencies, so the helpers below import ``pytest`` only when they run.
def assert_str_is_uuid(value: str) -> None:
    import pytest

    try:
        UUID(value)
    except ValueError:
        pytest.fail("Invalid UUID")


def assert_int_is_uuid(value: int) -> None:
    import pytest

    try:
        UUID(int=value)
    except ValueError:
        pytest.fail("Invalid UUID")


def init_without_logging(domain: Domain) -> None:
    """Initialize ``domain`` without traversal and without configuring logging.

    Use it for a domain initialized at import time in a module that a
    ``conftest.py`` imports. pytest loads the conftest files of the paths on its
    command line before it adds a handler to the root logger, so a plain
    ``init()`` would configure logging for the whole session.
    """
    with mock.patch.dict(os.environ, {"PROTEAN_NO_AUTO_LOGGING": "1"}):
        domain.init(traverse=False)


@contextlib.contextmanager
def isolated_filesystem() -> Iterator[str]:
    """Create a temporary directory and chdir into it until the context exits.

    Typer's test runner does not subclass Click's ``CliRunner``. Typer's runner
    therefore lacks ``isolated_filesystem``. On exit, the helper restores the
    working directory and removes the temporary directory.
    """
    cwd = os.getcwd()
    temp_dir = tempfile.mkdtemp()
    os.chdir(temp_dir)
    try:
        yield temp_dir
    finally:
        os.chdir(cwd)
        try:
            shutil.rmtree(temp_dir)
        except OSError:
            # A test may have made an entry read-only. A failure on the retry still
            # raises.
            for root, dirs, files in os.walk(temp_dir):
                for name in (*dirs, *files):
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(root, name), stat.S_IRWXU)
            shutil.rmtree(temp_dir)


def change_working_directory_to(path):
    """Chdir into ``support/domains/<path>`` and put it on ``sys.path``.

    The test can then import the modules in that directory.
    """
    test_path = (SUPPORT_DOMAINS / path).resolve()

    os.chdir(test_path)
    sys.path.insert(0, str(test_path))


def forget_support_modules(before: set[str]) -> None:
    """Remove the ``support/domains`` modules missing from ``before``.

    ``before`` holds the ``sys.modules`` names to keep. A support module can have
    a short top-level name such as ``domain``, and a leftover one would answer the
    next import of that name.
    """
    # A nested namespace package cannot give its path once its parent is gone, so
    # find every module before removing any.
    added = [n for n in sys.modules.keys() - before if _is_support_module(n)]
    for name in added:
        del sys.modules[name]


def _is_support_module(name: str) -> bool:
    module = sys.modules[name]
    if file := getattr(module, "__file__", None):
        return _in_support_domains(file)
    # A folder without ``__init__.py`` imports as a package with no ``__file__``.
    try:
        folders = list(getattr(module, "__path__", None) or ())
    except (KeyError, ModuleNotFoundError):
        # Another cleanup removed the package's parent.
        return False
    return any(map(_in_support_domains, folders))


def close_support_domains() -> None:
    """Close each live domain loaded from ``support/domains``.

    That covers each domain that holds a folder there, each domain that holds a
    class there, and each domain a loaded module there defines. ``protean shell``
    initialises its domain without traversal, so that domain claims no folder.
    """
    from protean.utils import folders

    for root, domain in folders.claimed_folders():
        if root.is_relative_to(SUPPORT_DOMAINS):
            domain.close()
    _close_domains_holding_classes()
    _close_domains_defined()


def _close_domains_holding_classes() -> None:
    # The root conftest drops the folder claims a test left open without
    # closing the domain, so such a domain still holds its folder's classes.
    from protean.utils import folders
    from protean.utils.class_form import HELD_BY, folder_candidates

    for cls in folder_candidates():
        # The autouse IR fixture calls this after every test, and the
        # candidates grow with the run, so skip unheld classes first.
        holder = cls.__dict__.get(HELD_BY)
        if holder is None or holder._closed:
            continue
        file = folders.class_file(cls)
        if file is None or not _in_support_domains(file):
            continue
        # Closing a holder hands a shared class to the next live sharer.
        while (holder := cls.__dict__.get(HELD_BY)) is not None and not holder._closed:
            holder.close()


@functools.cache
def _in_support_domains(file: str) -> bool:
    # ``os.path.realpath`` still works at teardown of a test that patches
    # ``Path.resolve``.
    return Path(os.path.realpath(file)).is_relative_to(SUPPORT_DOMAINS)


def _close_domains_defined() -> None:
    from protean.domain import Domain

    for module in list(sys.modules.values()):
        file = getattr(module, "__file__", None)
        if not file or not _in_support_domains(file):
            continue
        for value in list(vars(module).values()):
            if isinstance(value, Domain) and not value._closed:
                value.close()


@contextlib.contextmanager
def module_unavailable(*names: str, reload: tuple[str, ...] = ()) -> Iterator[None]:
    """Simulate uninstalled optional packages in ``sys.modules``, then restore it on exit.

    The helper removes each name in ``names`` and its submodules from
    ``sys.modules``. It then sets each top-level name to ``None``. An
    ``import <name>`` then raises ``ModuleNotFoundError`` and
    ``importlib.util.find_spec(name)`` returns ``None``. An uninstalled package
    gives the same exception type and spec result. The dependency guards check
    those two values. Only the error message differs: it reads
    "None in sys.modules".

    Names in ``reload`` only leave ``sys.modules``, so they run again on the
    next import. When a Protean package lazily imports an absent extra, pass it
    in ``reload``. Its ``__init__`` then runs again and hits the missing import.
    """
    to_clear = {
        key
        for key in list(sys.modules)
        if any(key == n or key.startswith(f"{n}.") for n in (*names, *reload))
    }
    saved = {key: sys.modules[key] for key in to_clear}
    for key in to_clear:
        del sys.modules[key]
    for name in names:
        sys.modules[name] = None  # type: ignore[assignment]
    try:
        yield
    finally:
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def has_key_or_attr(obj, name):
    try:
        return name in obj
    except TypeError:
        return hasattr(obj, name)


def get_value_from_key_or_attr(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


class DictRedis:
    """Hold in a dict the keys ``IdempotencyStore`` reads and writes."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key):
        return self.data.get(key)

    def setex(self, key, ttl, value):
        self.data[key] = value

    def eval(self, _script, _numkeys, key, entry, ttl, success_entry, success):
        # Python copy of IdempotencyStore._SET_KEEPING_SUCCESS.
        current = self.data.get(key)
        if current and json.loads(current)["status"] == success:
            entry = success_entry
        self.setex(key, ttl, entry)

    def transaction(self, func, *_keys):
        func(self)

    def multi(self):
        pass

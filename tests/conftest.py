import argparse
import asyncio
import contextlib
import logging
import os
import re
import sys
import zlib
from typing import Any

import pytest
import structlog

from protean.infra.event_store import EventStore
from tests.logging_isolation import LoggingSnapshot
from tests.shared import (
    ELASTICSEARCH_URI,
    MARIADB_URI,
    MESSAGE_DB_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_PSYCOPG2_URI,
    POSTGRES_URI,
    REDIS_URI,
    forget_support_modules,
    provider_adapter,
)
from tests.support.copier_git import no_git_call_per_file

# The folder assignment tests copy `folder_trees` and `upgrade_trees` into
# `tmp_path` and import the copies. Collecting the originals would run their class
# statements. Collecting `domains` would import its modules by top-level names such
# as `domain`, because `--doctest-modules` imports every file it collects.
collect_ignore = ["support/domains", "support/folder_trees", "support/upgrade_trees"]

pytest_plugins = ["tests.xdist_coverage"]


def pytest_configure(config):
    # Tests import elements from the `docs_src` examples.
    docs_src_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "../docs_src")
    )
    sys.path.insert(0, docs_src_path)

    # Click wraps its error and help output to the terminal width.
    # `CliRunner` inherits the ambient environment. A long `tmp_path` can make
    # Click break the line inside an asserted phrase. The substring assertion
    # then fails. For example, `test_empty_note_aborts` asserts
    # "non-empty string 'note'". On a machine with long temp paths it gets
    # "non-empty string \n'note'". CI never sees this. Setting the width here
    # covers every `CliRunner()` in the suite, including one added later. A
    # per-instance argument would miss a new runner.
    os.environ["COLUMNS"] = "1000"

    # Tests outside tests/conformance/ import elements from the database suite,
    # whose modules apply these markers at import. The conformance plugin
    # registers them too late when pytest collects those tests first.
    config.addinivalue_line("markers", "requires(*flags): see tests/conformance")
    config.addinivalue_line("markers", "requires_any(*flags): see tests/conformance")


def _parse_shard(value: str) -> tuple[int, int]:
    """Return the part number and the number of parts in a ``--shard`` value."""
    match = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", value)
    if match is None or int(match[1]) > int(match[2]):
        raise argparse.ArgumentTypeError(
            f"'{value}' is not N/TOTAL with N from 1 to TOTAL, such as 1/2"
        )
    return int(match[1]), int(match[2])


def pytest_addoption(parser):
    parser.addoption(
        "--slow", action="store_true", default=False, help="Run slow tests"
    )
    parser.addoption(
        "--pending", action="store_true", default=False, help="Show pending tests"
    )
    parser.addoption(
        "--sqlite", action="store_true", default=False, help="Run Sqlite tests"
    )
    parser.addoption(
        "--postgresql", action="store_true", default=False, help="Run Postgresql tests"
    )
    parser.addoption(
        "--mssql", action="store_true", default=False, help="Run MSSQL tests"
    )
    parser.addoption(
        "--mysql",
        action="store_true",
        default=False,
        help="Run MySQL/MariaDB tests",
    )
    parser.addoption(
        "--elasticsearch",
        action="store_true",
        default=False,
        help="Run Elasticsearch tests",
    )
    parser.addoption(
        "--redis", action="store_true", default=False, help="Run Redis based tests"
    )
    parser.addoption(
        "--message_db", action="store_true", default=False, help="Run Redis based tests"
    )
    parser.addoption(
        "--service-tests",
        action="store",
        default="all",
        choices=("all", "none", "only"),
        help=(
            "Keep every test (all), leave out the tests that need a service "
            "(none), or keep only those (only)"
        ),
    )
    parser.addoption(
        "--shard",
        type=_parse_shard,
        default=None,
        metavar="N/TOTAL",
        help="Keep only the test files of part N when the files are split into TOTAL parts",
    )

    parser.addoption(
        "--database",
        action="store_true",
        default=False,
        help="Database test marker",
    )
    parser.addoption(
        "--db",
        action="store",
        default="MEMORY",
        help="Run tests against a Database type",
    )

    parser.addoption(
        "--eventstore",
        action="store_true",
        default=False,
        help="Eventstore test marker",
    )
    parser.addoption(
        "--store",
        action="store",
        default="MEMORY",
        help="Run tests against a Eventstore type",
    )

    parser.addoption(
        "--broker_common",
        action="store_true",
        default=False,
        help="Broker test marker",
    )
    parser.addoption(
        "--broker",
        action="store",
        default="INLINE",
        help="Run tests against a Broker type",
    )


# The keywords whose tests need a running service, each switched on by the
# option of the same name. ``item.keywords`` holds a test's markers and also the
# names of its parent packages, so a test under ``mssql/`` needs MSSQL even
# without the ``mssql`` marker. ``-m`` sees only markers, which is why
# ``--service-tests`` selects with this list.
SERVICE_KEYWORDS = (
    "sqlite",
    "postgresql",
    "elasticsearch",
    "mssql",
    "mysql",
    "redis",
    "message_db",
)


def _select_service_tests(config, items) -> None:
    """Apply ``--service-tests``, with the same check as the skips below."""
    choice = config.getoption("--service-tests")
    if choice == "all":
        return

    keep_service_tests = choice == "only"
    selected = []
    deselected = []
    for item in items:
        needs_service = any(keyword in item.keywords for keyword in SERVICE_KEYWORDS)
        if needs_service == keep_service_tests:
            selected.append(item)
        else:
            deselected.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


def _select_shard(config, items) -> None:
    """Apply ``--shard``. Every test of a file goes to the same part."""
    shard = config.getoption("--shard")
    if shard is None:
        return

    number, total = shard
    selected = []
    deselected = []
    for item in items:
        # ``hash()`` of a string differs between processes, and the parts run on
        # different machines.
        path = item.nodeid.split("::")[0]
        in_shard = zlib.crc32(path.encode()) % total == number - 1
        (selected if in_shard else deselected).append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


def _services_that_share_a_worker(needs: list[set[str]]) -> list[set[str]]:
    """Merge the sets of services in ``needs`` that have a service in common."""
    groups: list[set[str]] = []
    for services in needs:
        joined = [group for group in groups if group & services]
        groups = [group for group in groups if not group & services]
        groups.append(services.union(*joined))
    return groups


def _group_service_tests(config, items) -> None:
    """Choose the tests that ``--dist loadgroup`` keeps on one worker.

    The tests of one server share its database, so they stay together. A test that
    needs two servers joins the tests of both. SQLite has no server, so its tests
    stay together only within a file, as every other test does.
    """
    # xdist resets ``dist`` to "no" in a worker and sets this option instead.
    if not getattr(config.option, "loadgroup", False):
        return

    servers = [keyword for keyword in SERVICE_KEYWORDS if keyword != "sqlite"]
    needs = [{s for s in servers if s in item.keywords} for item in items]
    groups = _services_that_share_a_worker([services for services in needs if services])
    names = {service: "-".join(sorted(group)) for group in groups for service in group}
    for item, services in zip(items, needs, strict=True):
        group = names[min(services)] if services else item.nodeid.split("::")[0]
        item.add_marker(pytest.mark.xdist_group(group))


# The markers whose tests run only when the option of the same name is given,
# in the order their skips are added to a test.
OPT_IN_MARKERS = (
    "slow",
    "pending",
    "sqlite",
    "postgresql",
    "elasticsearch",
    "mssql",
    "mysql",
    "redis",
    "message_db",
)

# The database capability markers whose tests need the ``db`` fixture.
DATABASE_CAPABILITY_MARKERS = (
    "basic_storage",
    "transactional",
    "sa_provider",
)


def _skip_opt_in_tests(config, items) -> None:
    skips = {
        marker: pytest.mark.skip(reason=f"need --{marker} option to run")
        for marker in OPT_IN_MARKERS
        if not config.getoption(f"--{marker}")
    }
    for item in items:
        for marker, skip in skips.items():
            if marker in item.keywords:
                item.add_marker(skip)


def _needs_database(item) -> bool:
    if item.get_closest_marker("database"):
        return True
    return any(
        item.get_closest_marker(marker_name)
        for marker_name in DATABASE_CAPABILITY_MARKERS
    )


def pytest_collection_modifyitems(config, items):
    _select_service_tests(config, items)
    _select_shard(config, items)
    _group_service_tests(config, items)
    _skip_opt_in_tests(config, items)

    for item in items:
        if _needs_database(item):
            item.fixturenames.append("db")


@pytest.fixture(scope="session")
def store_config(request):
    try:
        return {
            "MEMORY": {
                "provider": "memory",
            },
            "MESSAGE_DB": {
                "provider": "message_db",
                "database_uri": MESSAGE_DB_URI,
            },
        }[request.config.getoption("--store", "MEMORY")]
    except KeyError as e:
        raise KeyError(
            f"Invalid store option: {request.config.getoption('--store')}"
        ) from e


@pytest.fixture(scope="session")
def db_config(request, tmp_path_factory):
    try:
        return {
            "MEMORY": {"provider": "memory"},
            "POSTGRESQL": {
                "provider": "postgresql",
                "database_uri": POSTGRES_URI,
                "pool_size": 1,
                "max_overflow": 2,
            },
            "POSTGRESQL_PSYCOPG2": {
                "provider": "postgresql",
                "database_uri": POSTGRES_PSYCOPG2_URI,
                "pool_size": 1,
                "max_overflow": 2,
            },
            "ELASTICSEARCH": {
                "provider": "elasticsearch",
                "database": "elasticsearch",
                "database_uri": ELASTICSEARCH_URI,
            },
            "SQLITE": {
                "provider": "sqlite",
                "database_uri": f"sqlite:///{tmp_path_factory.getbasetemp() / 'test.db'}",
            },
            "MSSQL": {
                "provider": "mssql",
                "database_uri": MSSQL_URI,
                "pool_size": 1,
                "max_overflow": 2,
            },
            "MYSQL": {
                "provider": "mysql",
                "database_uri": MYSQL_URI,
                "pool_size": 1,
                "max_overflow": 2,
            },
            "MARIADB": {
                "provider": "mysql",
                "database_uri": MARIADB_URI,
                "pool_size": 1,
                "max_overflow": 2,
            },
        }[request.config.getoption("--db", "MEMORY")]
    except KeyError as e:
        raise KeyError(
            f"Invalid database option: {request.config.getoption('--db')}"
        ) from e


@pytest.fixture(scope="session")
def broker_config(request):
    # Redis brokers use separate databases because tests may run in parallel.
    return {
        "INLINE": {"provider": "inline"},
        "REDIS": {
            "provider": "redis",
            "URI": f"{REDIS_URI}/2",
            "TTL": 300,
        },
        "REDIS_PUBSUB": {
            "provider": "redis_pubsub",
            "URI": f"{REDIS_URI}/3",
            "TTL": 300,
        },
    }[request.config.getoption("--broker", "INLINE")]


@pytest.fixture(autouse=True)
def restore_folder_claims():
    """Drop the folder claims of every domain a test left open."""
    from protean.utils import folders

    before = dict(folders._claims)
    yield
    folders._claims.clear()
    folders._claims.update(before)


@pytest.fixture(autouse=True)
def test_domain(db_config, store_config, broker_config, request):
    if "no_test_domain" in request.keywords:
        yield
    else:
        from protean.domain import Domain

        domain = Domain(name="Test")

        domain.config["databases"]["default"] = db_config
        domain.config["event_store"] = store_config
        domain.config["brokers"]["default"] = broker_config

        domain.config["command_processing"] = "sync"
        domain.config["event_processing"] = "sync"
        domain.config["message_processing"] = "sync"
        # A handler that runs past the slow threshold on a loaded CI runner
        # would log "slow" where a test expects "ok". Tests of slow detection
        # set their own threshold.
        domain.config["logging"]["slow_handler_threshold_ms"] = 0

        # Tests that do no domain setup of their own rely on this initialization.
        domain._initialize()

        with domain.domain_context():
            yield domain

        # ``run_around_tests`` depends on this fixture, so its teardown has
        # closed the providers by now. Closing earlier breaks the Elasticsearch
        # teardowns.
        domain.close()


SMALL_READ_PAGE = 10


@pytest.fixture
def small_read_page(monkeypatch, test_domain):
    """Make one event store read page ``SMALL_READ_PAGE`` rows instead of 1,000.

    It lowers the default page size of the ``EventStore`` service readers and the
    configured adapter's readers. A test can then write a stream longer than one
    page in a few rows. Writing 1,000 rows to the memory store takes
    minutes. A caller that passes its own page size, such as
    ``limit=1_000_000``, keeps it.
    """
    store_cls = type(test_domain.event_store._adapter)
    for func in (
        EventStore.read,
        EventStore._read_raw,
        EventStore._read_with_snapshot_positions,
        store_cls.get_stream_messages,
        store_cls.get_category_messages,
        store_cls.get_all_messages,
    ):
        defaults = func.__defaults__
        assert defaults is not None and defaults[-1] == 1000
        monkeypatch.setattr(func, "__defaults__", (*defaults[:-1], SMALL_READ_PAGE))

    for func in (
        EventStore.read_all,
        EventStore._read_all_raw,
        EventStore._read_stream_fully,
    ):
        kwdefaults = func.__kwdefaults__
        assert kwdefaults is not None and kwdefaults["page_size"] == 1000
        monkeypatch.setitem(kwdefaults, "page_size", SMALL_READ_PAGE)
    return SMALL_READ_PAGE


@pytest.fixture()
def broker(test_domain):
    return test_domain.brokers["default"]


@pytest.fixture
def db(test_domain):
    """Create the database structures of registered elements, and drop them after.

    ``pytest_collection_modifyitems`` adds this fixture to every test that needs
    a database.
    """
    provider_adapter(test_domain, "default").create_schema()

    yield

    provider_adapter(test_domain, "default").drop_schema()

    # An empty registry makes the providers' `clear()` in `run_around_tests` a
    # no-op.
    test_domain.registry._reset()


REDIS_ADAPTER_MODULES = (
    "protean.adapters.broker.redis",
    "protean.adapters.broker.redis_pubsub",
    "protean.adapters.cache.redis",
)


def _on_redis(broker_or_cache) -> bool:
    """Return True when the broker or cache talks to a Redis server."""
    return type(broker_or_cache._adapter).__module__ in REDIS_ADAPTER_MODULES


def clear_brokers_and_caches(domain, clear_redis: bool) -> None:
    """Clear the domain's brokers and caches, and its Redis ones only when clear_redis."""
    # Some test domains point at a real Redis. On a host where Redis stays up,
    # a flush from a run without --redis deletes the streams of another run
    # that is using that Redis database.
    for broker in domain.brokers.values():
        if clear_redis or not _on_redis(broker):
            broker.clear()

    for cache in domain.caches.values():
        if clear_redis or not _on_redis(cache):
            cache.clear()


@pytest.fixture(autouse=True)
def run_around_tests(test_domain, request):
    yield

    if test_domain:
        for provider_name in test_domain.databases:
            provider = provider_adapter(test_domain, provider_name)
            try:
                provider.clear()
            finally:
                # A failed `clear()`, such as on tables already dropped, must
                # still close the connections, or they leak.
                provider.close()

        clear_brokers_and_caches(test_domain, request.config.getoption("--redis"))

        if test_domain.event_store._adapter:
            try:
                # `_isolate_message_db` truncates the shared Message-DB store
                # before each `message_db` test. Teardown then only releases the
                # pool for those tests. Other stores, such as memory, reset here.
                if "message_db" not in request.keywords:
                    test_domain.event_store._adapter.clear()
            finally:
                # A failed `clear()` must still release the connections, or the
                # pool runs out.
                test_domain.event_store._adapter.close()


@pytest.fixture(autouse=True)
def _isolate_message_db(request):
    """Give every ``message_db``-marked test a clean shared store.

    The Message-DB adapter tests share one Postgres ``message-db`` database. Its
    ``$all`` stream tail and per-stream version counters are global to the
    process. In a single-process run of the full matrix, data from an earlier
    Message-DB test changes the result of a later ``$all``-tail read. That read
    then fails intermittently, depending on execution order. The fixture resets
    the store before each marked test, so no test depends on a predecessor
    cleaning up after itself.

    The reset is a whole-store ``TRUNCATE``. It assumes that Message-DB tests run
    in a single process against the shared database. The ``protean test`` full
    matrix runs them that way, with no ``pytest-xdist``. With two processes, one
    process's truncate would wipe the other's in-flight writes.

    A test without the marker never imports ``psycopg2`` or touches the store. A
    marked test reaches the reset only under ``--message_db``. Without that
    option, pytest skips the test before fixture setup runs.
    """
    if "message_db" not in request.keywords:
        yield
        return

    from tests.shared import reset_message_db

    reset_message_db()
    yield


@pytest.fixture(autouse=True)
def _child_pytest_keeps_default_order(monkeypatch):
    # A child pytest started inside a test, such as the one ``protean verify``
    # runs in a temporary project, inherits this environment but not the
    # repo's ``addopts``, so pytest-randomly would shuffle and reseed it. The
    # variable is set per test and not for the session: xdist workers read
    # ``PYTEST_ADDOPTS`` when they start, and a session-wide value would turn
    # off the shuffle in a run that asks for one.
    existing = os.environ.get("PYTEST_ADDOPTS", "")
    monkeypatch.setenv("PYTEST_ADDOPTS", f"{existing} -p no:randomly".strip())


@pytest.fixture(autouse=True)
def auto_set_and_close_loop(monkeypatch):
    # `Engine.__init__` creates its own loop with `asyncio.new_event_loop()`.
    # It closes that loop only at the end of `run()`. If a test constructs an
    # Engine and never runs it, the loop's file descriptors leak. The same leak
    # happens when any code creates a loop and never closes it. Such a loop is
    # never the thread's current loop. Closing only the current loop misses it.
    # Across the suite the leaked descriptors reach the process limit, and the
    # process raises "OSError: Too many open files". Wrapping
    # `asyncio.new_event_loop` for the test records every loop created, and
    # teardown closes each one.
    created_loops: list[asyncio.AbstractEventLoop] = []
    real_new_event_loop = asyncio.new_event_loop

    def tracking_new_event_loop() -> asyncio.AbstractEventLoop:
        loop = real_new_event_loop()
        created_loops.append(loop)
        return loop

    # `Engine` and tests call the `asyncio.new_event_loop()` re-export, and
    # `asyncio.Runner` (pytest-asyncio) calls `events.new_event_loop()`
    # directly, so the tracker patches both names.
    monkeypatch.setattr(asyncio, "new_event_loop", tracking_new_event_loop)
    monkeypatch.setattr(asyncio.events, "new_event_loop", tracking_new_event_loop)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    yield

    # Stop tracking before running our own teardown coroutines.
    monkeypatch.setattr(asyncio, "new_event_loop", real_new_event_loop)
    monkeypatch.setattr(asyncio.events, "new_event_loop", real_new_event_loop)

    try:
        current_loop = asyncio.get_event_loop()
    except RuntimeError:
        current_loop = None

    seen: set[int] = set()
    for active_loop in [*created_loops, current_loop]:
        if active_loop is None or id(active_loop) in seen:
            continue
        seen.add(id(active_loop))
        if active_loop.is_closed() or active_loop.is_running():
            continue
        pending = [t for t in asyncio.all_tasks(active_loop) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            active_loop.run_until_complete(
                asyncio.gather(*pending, return_exceptions=True)
            )
        active_loop.close()

    asyncio.set_event_loop(None)


@pytest.fixture(autouse=True)
def _close_test_clients(monkeypatch):
    # `TestClient` subclasses `httpx.Client`, whose connection pool holds
    # sockets open until `close()`. Observatory and FastAPI integration tests
    # build clients in fixtures and inline without closing them. Their
    # descriptors add up across the suite until the process runs out. Closing
    # each tracked client at teardown covers every call site without editing
    # it. `fastapi`'s `TestClient` re-exports Starlette's, so patching the one
    # class covers both import paths.
    try:
        from starlette.testclient import TestClient
    except ImportError:
        yield
        return

    created: list[Any] = []
    real_init = TestClient.__init__

    def tracking_init(self: Any, *args: Any, **kwargs: Any) -> None:
        real_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(TestClient, "__init__", tracking_init)

    yield

    for client in created:
        with contextlib.suppress(Exception):
            client.close()


@pytest.fixture(scope="module", autouse=True)
def _fd_report(request):
    # Set `PROTEAN_FD_REPORT=1` to log the change in open descriptors across
    # each test module and find descriptor leaks. `num_fds()` covers Linux and
    # macOS, where `/proc/self/fd` covers only Linux. On Windows, psutil gives
    # `num_handles()` instead.
    if not os.environ.get("PROTEAN_FD_REPORT"):
        yield
        return

    import psutil

    proc = psutil.Process()
    count = getattr(proc, "num_fds", None) or getattr(proc, "num_handles", None)
    if count is None:  # pragma: no cover - no descriptor metric on this platform
        yield
        return

    before = count()
    yield
    after = count()
    sys.stderr.write(
        f"\n[fd-report] {request.node.nodeid}: "
        f"{before} -> {after} (delta {after - before:+d})\n"
    )


@pytest.fixture(scope="session")
def no_git_call_per_rendered_file():
    """Render projects without copier's ``git config`` call for each file."""
    with no_git_call_per_file():
        yield


@pytest.fixture(autouse=True)
def _restore_working_directory():
    """Put the process's working directory back after every test.

    Many tests ``os.chdir`` into a support domain (``change_working_directory_to``)
    and not all of them change back. A later test that opens a path relative to
    the repository root then fails, depending on which tests ran before it in
    the same process, which ``pytest-xdist`` changes.
    """
    cwd = os.getcwd()
    yield
    if os.getcwd() != cwd:
        os.chdir(cwd)


@pytest.fixture(autouse=True)
def _forget_support_modules():
    """Remove the support domain modules a test imports from ``sys.modules``.

    A later test that loads a module of the same name would otherwise get the
    earlier one, depending on which tests ran before it in the same process.
    """
    before = set(sys.modules)
    yield
    # `close_support_domains` finds domains through `sys.modules`. A test module's
    # own fixture calls it, and that fixture tears down before this one.
    forget_support_modules(before)


@pytest.fixture(scope="session", autouse=True)
def _no_structlog_logger_cache():
    """Keep structlog from caching loggers for the whole session.

    ``configure_logging`` passes ``cache_logger_on_first_use=True``. A cached
    module-level logger keeps the processor chain of the configuration that
    was active the first time it logged, and restoring the configuration
    afterwards does not reach it. Tests turn the cache off so every logger
    follows the configuration of the test it runs in.

    A test that needs the cache (to check what ``configure_logging`` asks
    for) patches ``structlog.configure`` back to its ``__wrapped__``.
    """
    real_configure = structlog.configure

    def configure_without_cache(*args: Any, **kwargs: Any) -> None:
        kwargs["cache_logger_on_first_use"] = False
        real_configure(*args, **kwargs)

    configure_without_cache.__wrapped__ = real_configure  # type: ignore[attr-defined]
    structlog.configure = configure_without_cache
    try:
        yield
    finally:
        structlog.configure = real_configure


@pytest.fixture(autouse=True)
def _isolate_logging_state():
    """Put the global logging configuration back after every test.

    A test that configures logging would otherwise change what a later test's
    ``caplog`` sees, so the suite would pass or fail depending on test order,
    which ``pytest-xdist`` changes. ``tests/logging_isolation.py`` lists what
    is saved and restored.
    """
    snapshot = LoggingSnapshot.take()
    yield
    snapshot.restore()


@pytest.fixture(scope="session", autouse=True)
def cleanup_logging_handlers():
    """Avoid a logging closed-resource error after the async app tests finish.

    See https://github.com/pytest-dev/pytest/issues/5502.
    """
    try:
        yield
    finally:
        for handler in logging.root.handlers[:]:
            if isinstance(handler, logging.StreamHandler):
                logging.root.removeHandler(handler)

"""Import the example's ``delegating_provider`` package by name from ``sys.path``.

The database registry stores an adapter by its dotted import path.
"""

import importlib
import os
import re
import subprocess
import sys
import threading
import tomllib
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from hooks.migration_guide import assemble
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    REPO_ROOT,
    domain_from_config,
    outcome_counts,
)

_EXAMPLE = DOCS_SRC / "guides" / "write-an-adapter" / "database"
if str(_EXAMPLE) not in sys.path:
    sys.path.insert(0, str(_EXAMPLE))

import delegating_provider

from protean import Aggregate, Entity
from protean.adapters.database.memory import MemoryDatabase
from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain
from protean.fields import field
from protean.infra.registry import databases
from protean.port.dao import REQUIRED_LOOKUPS
from protean.port.database import (
    DatabaseCapabilities,
    DatabasePort,
    RawQueryDatabasePort,
)
from tests.shared import provider_adapter
from tests.support.snippets import extract_toml_blocks

pytestmark = pytest.mark.no_test_domain

# Importing the example registers it, and every xdist worker imports this
# module at collection. Other tests read the registry's list of names, so the
# name is removed here and registered only while this module's tests run.
databases._paths.pop("delegating_memory", None)

# The suite runs in under a minute. The limit stops a run that hangs.
_CONFORMANCE_TIMEOUT = 300

_PAGE = DOCS / "guides" / "write-an-adapter" / "database.md"

# The retired pages, built from parts so that this file does not match its own
# search.
_RETIRED_PAGES = ["custom" + "-databases", "building" + "-adapters"]

# Every guide under docs/guides/write-an-adapter/ has these sections, in this
# order.
_SECTIONS = [
    "What does the adapter implement?",
    "Declare capabilities",
    "Write the adapter",
    "Register it with an entry point",
    "Run the conformance suite",
    "Configure it in `domain.toml`",
]

# For each flag that unlocks a sub-protocol and that the memory database
# declares, a node id prefix that matches only tests needing the flag, from
# the markers in tests/conformance/database/.
_DECLARED_FLAG_TESTS = {
    DatabaseCapabilities.RAW_QUERIES: "test_raw_queries.py::TestRawQueries::",
    DatabaseCapabilities.BOUNDED_DELETE: (
        "test_bulk_operations.py::TestDeleteTop::"
        "test_a_bounded_delete_provider_runs_the_dao_delete_top"
    ),
    DatabaseCapabilities.INSERT_IF_ABSENT: (
        "test_save_if_absent.py::TestSaveIfAbsentBesideALiveWriter::"
    ),
}

# Each sub-protocol the page names, with the flag that unlocks it.
_SUB_PROTOCOLS = [
    ("RawQueryDatabasePort", "RAW_QUERIES"),
    ("RawQueryDAOPort", "RAW_QUERIES"),
    ("SchemaMigrationDatabasePort", "SCHEMA_MIGRATIONS"),
    ("NativeClaimPort", "NATIVE_CLAIM"),
    ("ClaimCandidatesPort", "FILTERED_CLAIM_CANDIDATES"),
    ("BoundedDeletePort", "BOUNDED_DELETE"),
    ("InsertIfAbsentPort", "INSERT_IF_ABSENT"),
]


def _run_conformance_suite() -> subprocess.CompletedProcess[str]:
    """Run the database suite against the example, as a contributor would."""
    pythonpath = [str(_EXAMPLE)]
    if os.environ.get("PYTHONPATH"):
        pythonpath.append(os.environ["PYTHONPATH"])
    # The outer run's pytest and xdist settings must not reach the child run.
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_") and name != "PROTEAN_ENV"
    }
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    try:
        return _run_pytest(env)
    except subprocess.TimeoutExpired as exc:
        # pytest shows the exception message and not its attributes, so the
        # output the child wrote so far goes into the message.
        output = _text(exc.stdout) + _text(exc.stderr)
        raise TimeoutError(
            f"The conformance run took longer than {_CONFORMANCE_TIMEOUT}s. "
            f"Output so far:\n{output}"
        ) from exc


def _text(stream: str | bytes | None) -> str:
    if isinstance(stream, bytes):
        return stream.decode(errors="replace")
    return stream or ""


def _run_pytest(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/conformance/database",
            "-p",
            "delegating_provider",
            "--port",
            "database",
            "--adapter",
            "delegating_memory",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            "-q",
            "-rA",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=_CONFORMANCE_TIMEOUT,
    )


def _section(heading: str) -> str:
    text = _PAGE.read_text(encoding="utf-8")
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


class Customer(Aggregate):
    name: str = field(max_length=50)


class Order(Aggregate):
    number: str | None = field(max_length=50, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=50, default=None)


class Shipment(Aggregate, database="secondary"):
    carrier: str | None = field(max_length=50, default=None)
    parcels: list["Parcel"] = field(default_factory=list)


class Parcel(Entity, part_of=Shipment):
    label: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True, scope="module")
def registered_example() -> Iterator[None]:
    delegating_provider.register()
    yield
    databases._paths.pop("delegating_memory", None)


@pytest.fixture(scope="module")
def conformance_run() -> subprocess.CompletedProcess[str]:
    return _run_conformance_suite()


@pytest.fixture
def domain(tmp_path) -> Iterator[Domain]:
    domain = domain_from_config(
        "guides/write-an-adapter/database/domain.toml", tmp_path
    )
    domain.register(Customer)
    try:
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        # Customer belongs to one live domain at a time, so a failed init must
        # release it too
        domain.close()


@pytest.fixture
def two_database_domain(tmp_path) -> Iterator[Domain]:
    domain = domain_from_config(
        "guides/write-an-adapter/database/domain.toml", tmp_path
    )
    domain.config["databases"]["secondary"] = {"provider": "delegating_memory"}
    for element in (Order, OrderItem, Shipment, Parcel):
        domain.register(element)
    try:
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


def test_conformance_suite_passes_against_the_example(conformance_run):
    output = conformance_run.stdout + conformance_run.stderr

    assert conformance_run.returncode == 0, output
    counts = outcome_counts(conformance_run)
    assert counts.get("passed", 0) > 0, output
    assert "failed" not in counts and "errors" not in counts, output


def test_conformance_run_skips_exactly_the_flags_the_example_leaves_out(
    conformance_run, domain
):
    declared = provider_adapter(domain).capabilities

    # Iterating a Flag yields its single flags only, not composites like
    # BASIC_STORAGE.
    for flag in DatabaseCapabilities:
        # Whole words, so that FILTER does not match FILTERED_CLAIM_CANDIDATES
        skip_line = re.compile(rf"delegating_memory does not declare {flag.name}\b")
        if flag in declared:
            assert not skip_line.search(conformance_run.stdout), flag.name
        else:
            # The suite reports a flag the example does not declare as a skip.
            # Seeing that line shows the check above reads the real skip text.
            assert skip_line.search(conformance_run.stdout), flag.name


def test_every_declared_sub_protocol_flag_has_a_conformance_check(domain):
    declared = provider_adapter(domain).capabilities
    sub_protocol_flags = {DatabaseCapabilities[flag] for _, flag in _SUB_PROTOCOLS}

    assert {flag for flag in sub_protocol_flags if flag in declared} == set(
        _DECLARED_FLAG_TESTS
    )


def test_conformance_run_executes_the_tests_the_declared_flags_gate(
    conformance_run, domain
):
    declared = provider_adapter(domain).capabilities

    for flag, prefix in _DECLARED_FLAG_TESTS.items():
        assert flag in declared, flag.name
        passed_line = f"PASSED tests/conformance/database/{prefix}"
        assert passed_line in conformance_run.stdout, flag.name


def test_example_declares_the_memory_database_flags(domain):
    adapter = provider_adapter(domain)

    assert adapter.capabilities == (
        DatabaseCapabilities.IN_MEMORY
        | DatabaseCapabilities.BOUNDED_DELETE
        | DatabaseCapabilities.INSERT_IF_ABSENT
    )
    assert adapter.capabilities == adapter._delegate.capabilities


def test_domain_toml_builds_the_example_adapter(domain):
    adapter = provider_adapter(domain)

    assert isinstance(adapter, delegating_provider.DelegatingDatabase)
    assert isinstance(adapter._delegate, MemoryDatabase)


def test_adapter_stores_its_name_domain_and_config(domain):
    adapter = provider_adapter(domain)

    assert adapter.name == "default"
    assert adapter.domain is domain
    assert adapter.config["provider"] == "delegating_memory"


def test_entry_point_names_the_register_function():
    path = _EXAMPLE / "entry-points.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    target = data["project"]["entry-points"]["protean.databases"]["delegating_memory"]
    assert target == "delegating_provider:register"

    module_name, attribute = target.split(":")
    resolved = getattr(importlib.import_module(module_name), attribute)
    assert resolved is delegating_provider.register


def test_registry_loads_the_example_class():
    provider_cls = databases.get("delegating_memory")

    assert provider_cls is delegating_provider.DelegatingDatabase
    assert set(provider_cls.get_lookups()) >= REQUIRED_LOOKUPS


def test_example_implements_every_port_member():
    cls = delegating_provider.DelegatingDatabase

    assert cls.__abstractmethods__ == frozenset()
    assert RawQueryDatabasePort in cls.__mro__


class _RecordingDelegate:
    """Wraps a memory database and records the name of each member read on it."""

    def __init__(self, target: MemoryDatabase) -> None:
        self.target = target
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        value = getattr(self.target, name)
        if not callable(value):
            self.calls.append(name)
            return value

        def record(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            return value(*args, **kwargs)

        return record


# Each provider member, with a call that reaches it on the adapter. A call
# takes the adapter and the memory database the adapter delegates to.
_MEMBER_CALLS: dict[str, Callable[[Any, MemoryDatabase], object]] = {
    "capabilities": lambda adapter, _: adapter.capabilities,
    "get_session": lambda adapter, _: adapter.get_session(),
    "new_session": lambda adapter, _: adapter.new_session(),
    "commit": lambda adapter, memory: adapter.commit(memory.new_session()),
    "rollback": lambda adapter, memory: adapter.rollback(memory.new_session()),
    "flush": lambda adapter, memory: adapter.flush(memory.new_session()),
    "flush_early": lambda adapter, memory: adapter.flush_early(memory.new_session()),
    "get_connection": lambda adapter, _: adapter.get_connection(),
    "ping": lambda adapter, _: adapter.ping(),
    "health": lambda adapter, _: adapter.health(),
    "close": lambda adapter, _: adapter.close(),
    "create_schema": lambda adapter, _: adapter.create_schema(),
    "drop_schema": lambda adapter, _: adapter.drop_schema(),
    "dao_for": lambda adapter, memory: adapter.dao_for(
        Customer, memory.model_for(Customer)
    ),
    "model_for": lambda adapter, _: adapter.model_for(Customer),
    "raw": lambda adapter, _: adapter.raw('{"name": "Ada"}'),
    "clear": lambda adapter, _: adapter.clear(),
}


def test_every_port_member_has_a_forwarding_check():
    # The constructor sets these three, and the lookup mixin implements the
    # two lookup members.
    inherited = {"name", "domain", "config", "get_lookup", "get_lookups"}
    members = {
        name
        for cls in (DatabasePort, RawQueryDatabasePort)
        for name in vars(cls)
        if not name.startswith("_")
    } | set(DatabasePort.__annotations__)
    assert {"flush", "close", "create_schema", "drop_schema", "raw"} <= members

    # The class sets database_type and database_model_class itself and
    # forwards every other member.
    assert members - inherited - {"database_type", "database_model_class"} == set(
        _MEMBER_CALLS
    )
    missing = sorted(
        members - inherited - set(vars(delegating_provider.DelegatingDatabase))
    )
    assert missing == []


@pytest.mark.parametrize("member", sorted(_MEMBER_CALLS))
def test_example_forwards_the_member_to_the_delegate(domain, monkeypatch, member):
    adapter = provider_adapter(domain)
    memory = adapter._delegate
    recorder = _RecordingDelegate(memory)
    monkeypatch.setattr(adapter, "_delegate", recorder)

    _MEMBER_CALLS[member](adapter, memory)

    assert recorder.calls == [member]


def _commit_in_opposite_orders(
    domain: Domain, first: Callable[[], object], second: Callable[[], object]
) -> list[bool]:
    """Run two Units of Work on two threads, one ``first`` then ``second``, one reversed.

    Each thread waits for the other after both databases are enlisted, and
    again between its two steps. A thread that cannot finish its second step
    never commits.

    Returns:
        A ``True`` per Unit of Work that committed before the joins ended. Each
        of the two joins, run one after the other, waits up to 5 s.
    """
    both_enlisted = threading.Barrier(2)
    both_took_one_step = threading.Barrier(2)
    committed: list[bool] = []

    def in_order(*steps: Callable[[], object]) -> threading.Thread:
        def run() -> None:
            with domain.domain_context(), UnitOfWork() as uow:
                # A new session copies the store under the provider lock, so
                # both threads open both sessions before either flushes.
                uow.get_session("default")
                uow.get_session("secondary")
                both_enlisted.wait(timeout=5)
                steps[0]()
                both_took_one_step.wait(timeout=5)
                steps[1]()
            committed.append(True)

        # A daemon thread, so a deadlock fails the test without hanging pytest.
        return threading.Thread(target=run, daemon=True)

    threads = [in_order(first, second), in_order(second, first)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    return committed


def test_early_flushes_of_two_example_databases_in_opposite_orders_commit(
    two_database_domain,
):
    domain = two_database_domain

    def flush_orders():
        repo = domain.repository_for(Order)
        repo._dao.flush()

    def flush_shipments():
        repo = domain.repository_for(Shipment)
        repo._dao.flush()

    committed = _commit_in_opposite_orders(domain, flush_orders, flush_shipments)

    assert committed == [True, True]


def test_adds_with_children_to_two_example_databases_in_opposite_orders_commit(
    two_database_domain,
):
    domain = two_database_domain

    def add_order():
        domain.repository_for(Order).add(
            Order(number="O-1", items=[OrderItem(sku="pen"), OrderItem(sku="ink")])
        )

    def add_shipment():
        domain.repository_for(Shipment).add(
            Shipment(carrier="Post", parcels=[Parcel(label="A"), Parcel(label="B")])
        )

    committed = _commit_in_opposite_orders(domain, add_order, add_shipment)

    assert committed == [True, True]
    with domain.domain_context():
        orders = domain.repository_for(Order)._dao.query.all().items
        shipments = domain.repository_for(Shipment)._dao.query.all().items
        assert [sorted(item.sku for item in order.items) for order in orders] == [
            ["ink", "pen"],
            ["ink", "pen"],
        ]
        assert [
            sorted(parcel.label for parcel in shipment.parcels)
            for shipment in shipments
        ] == [["A", "B"], ["A", "B"]]


def test_saved_aggregate_is_stored_in_the_delegate(domain):
    repo = domain.repository_for(Customer)
    repo.add(Customer(id="c-1", name="Ada"))

    stored = provider_adapter(domain)._delegate._databases
    assert [list(rows) for rows in stored.values()] == [["c-1"]]
    customer = repo.get("c-1")
    assert (customer.id, customer.name) == ("c-1", "Ada")


def test_raw_query_through_the_database_service_returns_the_matching_rows(domain):
    domain.repository_for(Customer).add(Customer(id="c-1", name="Ada"))

    results = domain.databases["default"].raw('{"name": "Ada"}')
    assert [row["name"] for row in results] == ["Ada"]


def test_page_has_the_guide_sections_in_order():
    text = _PAGE.read_text(encoding="utf-8")

    headings = re.findall(r"^## (.+)$", text, flags=re.MULTILINE)
    assert headings == _SECTIONS


@pytest.mark.parametrize(("port", "flag"), _SUB_PROTOCOLS)
def test_page_names_each_sub_protocol_with_its_flag(port, flag):
    rows = [
        line
        for line in _section("Declare capabilities").splitlines()
        if line.startswith("|") and f"`{port}`" in line
    ]

    assert rows, port
    assert any(f"`{flag}`" in row for row in rows), port


def test_page_says_what_a_schema_migrations_adapter_implements():
    section = _section("Declare capabilities")

    for member in (
        "`metadata`",
        "`schema_migrator(directory)`",
        "`SchemaMigrator`",
        "- `init(domain_path)`",
        "- `migrate(message)`",
        '- `upgrade(revision="head", sql=False)`',
        "- `downgrade(revision, sql=False)`",
        "- `check()`",
    ):
        assert member in section, member


def test_each_toml_block_on_the_page_includes_one_example_file():
    blocks = extract_toml_blocks(_PAGE.read_text(encoding="utf-8"))
    assert blocks

    includes = sorted(block.source.strip() for block in blocks)
    assert includes == [
        '--8<-- "guides/write-an-adapter/database/domain.toml"',
        '--8<-- "guides/write-an-adapter/database/entry-points.toml"',
    ]


def test_conformance_section_shows_the_cli_command_and_the_source_checkout():
    section = _section("Run the conformance suite")

    assert "protean test test-adapter --port database --provider <name>" in section
    assert "source checkout" in section


@pytest.mark.parametrize(
    ("listing", "link"),
    [
        ("mkdocs.yml", "guides/write-an-adapter/database.md"),
        ("docs/overview/contents.md", "(../guides/write-an-adapter/database.md)"),
        ("docs/guides/write-an-adapter/index.md", "(database.md)"),
        ("docs/guides/how-do-i.md", "(./write-an-adapter/database.md)"),
    ],
)
def test_listing_links_to_the_guide(listing, link):
    assert link in (REPO_ROOT / listing).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("page", "link"),
    [
        (
            "docs/reference/api/ports/database.md",
            "(../../../guides/write-an-adapter/database.md)",
        ),
        (
            "docs/guides/migration/v0-19.md",
            "(../write-an-adapter/database.md#declare-capabilities)",
        ),
        (
            "docs/guides/migration/v0-19.md",
            "(../write-an-adapter/event-store.md)",
        ),
    ],
)
def test_page_links_to_the_guide_that_replaced_a_retired_page(page, link):
    assert link in assemble(REPO_ROOT / page)


def test_section_index_states_the_registry_facts():
    text = " ".join(
        (DOCS / "guides" / "write-an-adapter" / "index.md")
        .read_text(encoding="utf-8")
        .split()
    )

    assert "leaves an abstract method or property of its Port unimplemented" in text
    assert "raises `ConfigurationError` and names each missing member" in text
    assert "replaces a class registered earlier under the same name" in text
    assert "logs a warning" in text
    assert "tests/conformance/database/" in text


def test_no_page_or_test_links_to_the_retired_pages():
    folders = [DOCS, DOCS_SRC, REPO_ROOT / "tests"]
    paths = [REPO_ROOT / "mkdocs.yml"] + [
        path
        for folder in folders
        for path in folder.rglob("*")
        if path.suffix in {".md", ".py", ".toml", ".yml"} and path.is_file()
    ]
    assert len(paths) > 1

    found = [
        (str(path.relative_to(REPO_ROOT)), page)
        for path in paths
        for page in _RETIRED_PAGES
        if page in path.read_text(encoding="utf-8")
    ]
    assert found == []

"""Pages and ``docs_src`` examples name no adapter class or method the port rework removed.

ADRs, the changelog and the migration guides keep the old names, because they
record history. The pattern is the one the docs sweep ran with ``git grep -P``.
The walk reads tracked files only, as ``git grep`` does, and adds the
``docs_src`` TOML files, because adapter config blocks on the pages come from
them.
"""

import re
import subprocess

import pytest

from tests.docs.support import REPO_ROOT

pytestmark = pytest.mark.no_test_domain

REMOVED_NAME = re.compile(
    r"Base(Provider|Broker|EventStore|Cache|DAO|Lookup)\b|_data_reset|_create_database_artifacts|_drop_database_artifacts|flush_all|\._(write|read|read_last_message|publish|ensure_group|ensure_connection)\(|event_store\.store\b|\bhas_(capability|all_capabilities|any_capability)\b|\b(Provider|Broker)Registry\b|\b(RawQuery)?ProviderPort\b|\bProviderHealth\b|\bprotean\.port\.provider\b|\bprotean\.adapters\.repository\b|\b(Memory|SA|Postgresql|Sqlite|Mssql|Mysql|ES)Provider\b|\bdomain\.providers\b|\bprotean\.providers\b"
)

# Paths relative to the repository root that keep the old names.
EXCLUDED = re.compile(
    r"^(docs/adr/|docs/changelog\.md$|docs/guides/migration/|"
    r"docs_src/reference/migration/)"
)

PATHSPECS = ("docs/*.md", "docs_src/*.py", "docs_src/*.toml")


def _checked_files() -> list[str]:
    tracked = subprocess.run(
        ["git", "ls-files", "--", *PATHSPECS],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return sorted(path for path in tracked if not EXCLUDED.match(path))


def test_no_page_or_example_names_a_removed_port_name():
    files = _checked_files()
    assert any(path.startswith("docs/") for path in files)
    assert any(path.startswith("docs_src/") for path in files)

    found = [
        f"{path}:{number}: {line.strip()}"
        for path in files
        for number, line in enumerate(
            (REPO_ROOT / path).read_text(encoding="utf-8").splitlines(), start=1
        )
        if REMOVED_NAME.search(line)
    ]

    assert not found, "Lines name a removed port name:\n" + "\n".join(found)


# One entry per removed name, each line holding only that name, so a name
# dropped from the pattern fails its own case.
@pytest.mark.parametrize(
    "line",
    [
        "BaseProvider",
        "BaseBroker",
        "BaseEventStore",
        "BaseCache",
        "BaseDAO",
        "BaseLookup",
        "_data_reset",
        "_create_database_artifacts",
        "_drop_database_artifacts",
        "flush_all",
        "._write(",
        "._read(",
        "._read_last_message(",
        "._publish(",
        "._ensure_group(",
        "._ensure_connection(",
        "event_store.store",
        "has_capability",
        "has_all_capabilities",
        "has_any_capability",
        "ProviderRegistry",
        "BrokerRegistry",
        "ProviderPort",
        "RawQueryProviderPort",
        "ProviderHealth",
        "protean.port.provider",
        "protean.adapters.repository",
        "MemoryProvider",
        "SAProvider",
        "PostgresqlProvider",
        "SqliteProvider",
        "MssqlProvider",
        "MysqlProvider",
        "ESProvider",
        "domain.providers",
        "protean.providers",
    ],
)
def test_pattern_matches_a_removed_name(line):
    match = REMOVED_NAME.search(line)
    assert match
    assert match.group() == line


@pytest.mark.parametrize(
    "line",
    [
        'provider = "memory"',
        "class MyDatabase(DatabasePort):",
        "registry = AdapterRegistry(group)",
        "store.write_message(stream, message)",
        "EventStoreCapabilities.DURABLE in store.capabilities",
        "protean test test-adapter --port database --provider postgresql",
    ],
)
def test_pattern_skips_a_current_name(line):
    assert not REMOVED_NAME.search(line)


@pytest.mark.parametrize(
    "path",
    [
        "docs/adr/0049-adapter-ports-as-protocols.md",
        "docs/changelog.md",
        "docs/guides/migration/v0-19.md",
        "docs_src/reference/migration/v0-19/001.py",
    ],
)
def test_history_pages_are_excluded(path):
    assert EXCLUDED.match(path)


@pytest.mark.parametrize(
    "path",
    [
        "docs/concepts/ports-and-adapters/index.md",
        "docs/reference/glossary.md",
        "docs_src/adapters/eventstore/index/001.py",
    ],
)
def test_current_pages_are_checked(path):
    assert not EXCLUDED.match(path)

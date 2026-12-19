"""Pages and ``docs_src`` examples name no adapter class or method the port rework removed.

ADRs, the changelog and the migration guides keep the old names, because they
record history. The pattern is the one the docs sweep ran with ``git grep -P``.
"""

import re

import pytest

from tests.docs.support import DOCS, DOCS_SRC, REPO_ROOT

pytestmark = pytest.mark.no_test_domain

REMOVED_NAME = re.compile(
    r"Base(Provider|Broker|EventStore|Cache|DAO|Lookup)\b|_data_reset|_create_database_artifacts|_drop_database_artifacts|flush_all|\._(write|read|read_last_message|publish|ensure_group|ensure_connection)\(|event_store\.store\b|\bhas_(capability|all_capabilities|any_capability)\b|\b(Provider|Broker)Registry\b|\b(RawQuery)?ProviderPort\b|\bProviderHealth\b|\bprotean\.port\.provider\b|\bprotean\.adapters\.repository\b|\b(Memory|SA|Postgresql|Sqlite|Mssql|Mysql|ES)Provider\b|\bdomain\.providers\b|\bprotean\.providers\b"
)

# Paths relative to the repository root that keep the old names.
EXCLUDED = re.compile(
    r"^(docs/adr/|docs/changelog\.md$|docs/reference/migration/|"
    r"docs_src/reference/migration/)"
)


def _checked_files() -> list[str]:
    files = [*DOCS.rglob("*.md"), *DOCS_SRC.rglob("*.py")]
    relative = (path.relative_to(REPO_ROOT).as_posix() for path in files)
    return sorted(path for path in relative if not EXCLUDED.match(path))


def test_no_page_or_example_names_a_removed_port_name():
    files = _checked_files()
    assert any(path.startswith("docs/") for path in files)
    assert any(path.startswith("docs_src/") for path in files)

    found = [
        f"{path}:{number}: {line.strip()}"
        for path in files
        for number, line in enumerate(
            (REPO_ROOT / path).read_text().splitlines(), start=1
        )
        if REMOVED_NAME.search(line)
    ]

    assert not found, "Lines name a removed port name:\n" + "\n".join(found)


@pytest.mark.parametrize(
    "line",
    [
        "class MyProvider(BaseProvider):",
        "for provider in domain.providers.values():",
        "self._write(message)",
        "if store.has_capability(EventStoreCapabilities.DURABLE):",
        "domain.event_store.store.read(stream)",
        "from protean.port.provider import ProviderPort",
        "ProviderRegistry.get(name)",
        "provider = SAProvider(name, domain, config)",
    ],
)
def test_pattern_matches_a_removed_name(line):
    assert REMOVED_NAME.search(line)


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
        "docs/reference/migration/v0-19.md",
        "docs_src/reference/migration/v0-19/001.py",
    ],
)
def test_history_pages_are_excluded(path):
    assert EXCLUDED.match(path)


@pytest.mark.parametrize(
    "path",
    [
        "docs/concepts/ports-and-adapters/index.md",
        "docs/glossary.md",
        "docs_src/adapters/eventstore/index/001.py",
    ],
)
def test_current_pages_are_checked(path):
    assert not EXCLUDED.match(path)

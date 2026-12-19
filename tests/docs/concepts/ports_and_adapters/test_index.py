import importlib

import pytest

from protean.exceptions import ConfigurationError
from protean.port.event_store import EventStoreCapabilities
from tests.docs.support import DOCS, load_example

pytestmark = pytest.mark.no_test_domain


def _imports(module: str) -> bool:
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True


# The page shows the error for an install that has the PostgreSQL adapter.
# Without SQLAlchemy or a PostgreSQL driver, ``domain.init()`` fails earlier,
# with a different error, so the page's claim cannot be checked.
requires_postgresql_adapter = pytest.mark.skipif(
    not _imports("sqlalchemy") or not (_imports("psycopg") or _imports("psycopg2")),
    reason="needs SQLAlchemy and a PostgreSQL driver",
)


@requires_postgresql_adapter
def test_init_halts_when_the_database_cannot_be_reached():
    with pytest.raises(
        ConfigurationError,
        match=(
            "Could not connect to database at "
            "postgresql://postgres:\\*\\*\\*@localhost:5444/foobar"
        ),
    ):
        load_example("adapters/001/domain.py")


def test_in_memory_event_store_checks_versions_but_is_not_durable():
    example = load_example("concepts/ports-and-adapters/001/domain.py")

    assert example.capabilities == EventStoreCapabilities.CONSISTENT
    assert example.checks_versions is True
    assert example.survives_restart is False


PAGE = DOCS / "concepts" / "ports-and-adapters" / "index.md"


def _headings(text: str, level: str) -> list[str]:
    prefix = f"{level} "
    return [
        line[len(prefix) :] for line in text.splitlines() if line.startswith(prefix)
    ]


def test_page_explains_the_shape_once_and_gives_each_port_a_section():
    headings = _headings(PAGE.read_text(encoding="utf-8"), "##")

    assert headings.count("The shape of a port") == 1
    for port in ("Database", "Broker", "Cache", "Event store"):
        assert port in headings


def test_adapter_registry_section_names_one_group_per_port():
    text = PAGE.read_text(encoding="utf-8")
    section = text.split("## Adapter registry", 1)[1].split("\n## ", 1)[0]

    for group in (
        "`protean.databases`",
        "`protean.brokers`",
        "`protean.event_stores`",
        "`protean.caches`",
    ):
        assert group in section


def test_page_says_where_the_conformance_suites_live_and_how_to_run_them():
    text = PAGE.read_text(encoding="utf-8")

    assert "`tests/conformance/<port>/`" in text
    assert "`protean test test-adapter --port <port> --provider <name>`" in text
    assert "(../../reference/testing/conformance.md)" in text

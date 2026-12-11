"""Check that the published capability matrix matches what each provider declares in code.

Maintainers write `docs/reference/adapters/database/index.md` by hand, so a
provider can register, ship and run in the test matrix and never reach the table.
A reader uses that table to choose a database. When a database has no column, the
reader concludes that Protean has no adapter for it. A wrong tick lists a
capability the provider lacks. The tests derive the columns and the ticks from the providers
themselves.
"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path

import pytest

from protean.infra.registry import databases
from protean.port.database import DatabaseCapabilities

DOCS = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "reference"
    / "adapters"
    / "database"
    / "index.md"
)

pytestmark = pytest.mark.no_test_domain

# Column heading in the matrix for each registered provider name. The matrix is
# written for people, so it uses the product names.
_COLUMN_FOR_PROVIDER = {
    "memory": "Memory",
    "sqlite": "SQLite",
    "postgresql": "PostgreSQL",
    "mssql": "MSSQL",
    "mysql": "MySQL",
    "elasticsearch": "Elasticsearch",
}


def _matrix() -> tuple[list[str], dict[str, list[bool]]]:
    """Return the published table as (column headings, {capability: [ticked, ...]})."""
    lines = DOCS.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, line in enumerate(lines) if "Provider Capability Matrix" in line
    )

    header: list[str] | None = None
    rows: dict[str, list[bool]] = {}
    for line in _first_table(lines[start:]):
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if header is None:
            header = cells[1:]
            continue
        # A row of only colons, dashes and pipes is the alignment row.
        if set(cells[0]) <= set(":-—| "):
            continue
        rows[cells[0]] = [bool(cell) for cell in cells[1:]]

    assert header is not None, "no capability matrix found on the page"
    return header, rows


def _first_table(lines: list[str]) -> list[str]:
    """Return the first run of consecutive table lines in ``lines``."""
    table: list[str] = []
    for line in lines:
        if line.startswith("|"):
            table.append(line)
        elif table:
            break
    return table


def _provider_names() -> set[str]:
    """Return Protean's own provider names, from its entry points.

    ``databases.list()`` stays empty until a lookup starts plugin discovery. A
    guard over an empty set passes on every page, including a blank one.

    ``protean.databases`` is a public extension point, and this page documents no
    third-party provider. The names therefore come from the ``protean``
    distribution only. A guard over every installed distribution would import a
    third-party plugin to read its capabilities. It would then fail for every user
    who has one installed.
    """
    return {
        ep.name
        for ep in metadata.distribution("protean").entry_points.select(
            group="protean.databases"
        )
    }


def _declared(provider_name: str) -> DatabaseCapabilities:
    provider_cls = databases.get(provider_name)
    # ``capabilities`` is a property on the class. Reading it off the descriptor
    # needs no instance connected to a live server.
    return provider_cls.capabilities.fget(provider_cls)  # type: ignore[attr-defined]


def _install_a_third_party_provider(tmp_path, monkeypatch):
    """Put a distribution that advertises `protean.databases` on sys.path.

    `protean.databases` is a public extension point, so a user may have such a
    distribution installed.
    """
    dist = tmp_path / "acme_protean_db-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: acme-protean-db\nVersion: 1.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        "[protean.databases]\nacmedb = acme_protean_db:register\n", encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    metadata.MetadataPathFinder.invalidate_caches()


class TestCapabilityMatrix:
    def test_every_registered_provider_has_a_column(self):
        header, _ = _matrix()
        registered = _provider_names()

        missing = sorted(
            name
            for name in registered
            if _COLUMN_FOR_PROVIDER.get(name, name) not in header
        )
        assert not missing, (
            f"No column in the capability matrix for {missing}. A provider can "
            f"ship without reaching this table; MySQL did."
        )

    def test_every_tick_matches_what_the_provider_declares(self):
        header, rows = _matrix()

        for provider_name in sorted(_provider_names()):
            column = _COLUMN_FOR_PROVIDER.get(provider_name, provider_name)
            # test_every_registered_provider_has_a_column reports a missing column.
            if column not in header:
                continue
            index = header.index(column)
            declared = _declared(provider_name)

            for capability_name, ticks in rows.items():
                flag = getattr(DatabaseCapabilities, capability_name, None)
                if flag is None:
                    continue
                assert ticks[index] == (flag in declared), (
                    f"{column} / {capability_name}: the page says "
                    f"{'yes' if ticks[index] else 'no'}, the provider declares "
                    f"{'yes' if flag in declared else 'no'}."
                )

    def test_every_registered_provider_is_in_the_entry_point_snippet(self):
        # The snippet below the matrix quotes `pyproject.toml`.
        page = DOCS.read_text(encoding="utf-8")
        snippet = page.split("### Built-in Entry Points", 1)[1].split("```")[1]

        missing = sorted(
            name for name in _provider_names() if f"\n{name} = " not in snippet
        )
        assert not missing, f"Entry-point snippet does not list {missing}."

    def test_a_third_party_provider_does_not_fail_the_guard(
        self, tmp_path, monkeypatch
    ):
        _install_a_third_party_provider(tmp_path, monkeypatch)

        assert "acmedb" in {
            ep.name for ep in metadata.entry_points().select(group="protean.databases")
        }
        assert "acmedb" not in _provider_names()

        self.test_every_registered_provider_has_a_column()
        self.test_every_tick_matches_what_the_provider_declares()
        self.test_every_registered_provider_is_in_the_entry_point_snippet()

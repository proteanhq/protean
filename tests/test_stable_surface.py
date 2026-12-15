"""Check that `docs/reference/stable-surface.md` matches the shipped exports.

The page lists every public export with its compatibility tier. When the page and
`__all__` disagree, the page can list a removed name as Stable. It can also leave
out a name the code exports. The tests fail the build when the page and `__all__` disagree, so
a new export cannot ship without a tier.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import protean
import protean.exceptions
import protean.fields
import protean.infra
import protean.port.broker
import protean.port.cache
import protean.port.dao
import protean.port.database
import protean.port.event_store
import protean.port.health

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
PAGE = DOCS / "reference" / "stable-surface.md"

TIERS = {"Stable", "Provisional", "Internal"}

# Module name as written in the page -> the module whose __all__ it must match.
MODULES = {
    "protean": protean,
    "protean.fields": protean.fields,
    "protean.exceptions": protean.exceptions,
    "protean.port.event_store": protean.port.event_store,
    "protean.port.broker": protean.port.broker,
    "protean.port.cache": protean.port.cache,
    "protean.port.database": protean.port.database,
    "protean.port.dao": protean.port.dao,
    "protean.port.health": protean.port.health,
    "protean.infra": protean.infra,
}

# The adapter contract and the services that wrap it. Every export of these
# modules is Provisional until the contract has held across third-party use.
PROVISIONAL_MODULES = (
    "protean.port.event_store",
    "protean.port.broker",
    "protean.port.cache",
    "protean.port.database",
    "protean.port.dao",
    "protean.port.health",
    "protean.infra",
)

_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*(\w+)\s*\|$")


def _index() -> dict[tuple[str, str], str]:
    """Parse the export index into {(module, export): tier}."""
    if not PAGE.is_file():
        pytest.fail(f"{PAGE} is missing; the export index cannot be checked.")

    text = PAGE.read_text(encoding="utf-8")
    try:
        body = text.split("<!-- surface-index:start -->", 1)[1].split(
            "<!-- surface-index:end -->", 1
        )[0]
    except IndexError:  # pragma: no cover - guarded by its own test below
        pytest.fail(
            "stable-surface.md is missing the surface-index:start/end markers "
            "that delimit the normative export table."
        )

    entries: dict[tuple[str, str], str] = {}
    for line in body.splitlines():
        match = _ROW.match(line.strip())
        if not match:
            continue
        export, module, tier = match.groups()
        key = (module, export)
        if key in entries:
            # Without this check, the second row would win, and the page could list
            # one export under two tiers and pass every check below.
            pytest.fail(
                f"`{export}` is listed twice for {module} in the export index "
                f"(as {entries[key]} and {tier}). Each export gets one row."
            )
        entries[key] = tier
    return entries


@pytest.fixture(scope="module")
def index() -> dict[tuple[str, str], str]:
    return _index()


class TestExportIndexIsParseable:
    def test_page_exists(self):
        assert PAGE.is_file(), f"{PAGE} is missing"

    def test_index_covers_the_whole_shipped_surface(self, index):
        # A formatting change could empty every set below, and each comparison would
        # still pass. The expected count comes from the shipped code, so the check
        # holds if the surface shrinks.
        expected = sum(len(module.__all__) for module in MODULES.values())
        assert expected > 0
        assert len(index) == expected


class TestIndexMatchesShippedExports:
    @pytest.mark.parametrize("module_name", sorted(MODULES))
    def test_index_matches_dunder_all(self, index, module_name):
        documented = {export for module, export in index if module == module_name}
        shipped = set(MODULES[module_name].__all__)

        assert shipped, f"{module_name}.__all__ is unexpectedly empty"

        missing = shipped - documented
        assert not missing, (
            f"{module_name} exports {sorted(missing)} but stable-surface.md does "
            "not classify them. Add a row to the export index with the tier."
        )

        extra = documented - shipped
        assert not extra, (
            f"stable-surface.md lists {sorted(extra)} for {module_name}, but they "
            "are not in its __all__. Remove the rows or restore the exports."
        )

    @pytest.mark.parametrize("module_name", sorted(MODULES))
    def test_every_export_is_an_attribute(self, module_name):
        # `__all__` is a list of strings, so a name that was moved or renamed stays
        # in it. The index check compares strings and would still pass.
        module = MODULES[module_name]
        missing = [name for name in module.__all__ if not hasattr(module, name)]
        assert not missing, (
            f"{module_name}.__all__ names {missing}, which the module does not define."
        )

    def test_every_tier_is_recognised(self, index):
        unknown = {tier for tier in index.values() if tier not in TIERS}
        assert not unknown, f"Unknown tier(s) in the export index: {sorted(unknown)}"

    def test_custom_field_factory_is_stable(self, index):
        # `Custom` is in `protean.fields`. test_top_level_exports_are_all_stable checks
        # only the top-level `protean` module. The parametrized tier check asserts
        # only a recognised tier. Without this test, a move to Provisional would pass.
        assert index.get(("protean.fields", "Custom")) == "Stable", (
            "`Custom` must be classified Stable in the export index."
        )

    @pytest.mark.parametrize("module_name", PROVISIONAL_MODULES)
    def test_port_and_infra_exports_are_provisional(self, index, module_name):
        # The parametrized tier check asserts only a recognised tier. Without this
        # test, a port or service name could be listed Stable or Internal.
        rows = {
            export: tier
            for (module, export), tier in index.items()
            if module == module_name
        }
        assert rows, f"The export index has no rows for {module_name}"
        not_provisional = {
            export: tier for export, tier in rows.items() if tier != "Provisional"
        }
        assert not not_provisional, (
            f"{module_name} exports {not_provisional} are not Provisional."
        )

    def test_top_level_exports_are_all_stable(self, index):
        not_stable = {
            export
            for (module, export), tier in index.items()
            if module == "protean" and tier != "Stable"
        }
        assert not not_stable, (
            f"Top-level exports {sorted(not_stable)} are classified below Stable. "
            "Either promote them or stop exporting them from `protean`."
        )


# The compatibility promise. Every page quotes it word for word, so a reader can
# cite one sentence.
CONTRACT = "Code that runs warning-free on 1.N runs unmodified on 1.N+1."

CONTRACT_PAGES = (
    PAGE,
    DOCS / "reference" / "versioning-policy.md",
    REPO / "README.md",
    DOCS / "adr" / "0004-release-workflow-and-breaking-change-policy.md",
)


class TestPageStatesTheContract:
    @pytest.mark.parametrize("path", CONTRACT_PAGES, ids=lambda p: p.name)
    def test_contract_sentence_appears_verbatim(self, path):
        assert path.is_file(), f"{path} is missing"
        normalised = " ".join(path.read_text(encoding="utf-8").split())
        assert CONTRACT in normalised, (
            f"{path.name} does not contain the contract sentence verbatim. "
            f"Expected: {CONTRACT!r}"
        )

    def test_all_three_tiers_are_defined(self):
        text = PAGE.read_text(encoding="utf-8")
        for tier in TIERS:
            assert f"**{tier}.**" in text, f"Tier {tier} has no definition section"

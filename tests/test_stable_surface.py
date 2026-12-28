"""Check that `docs/reference/stable-surface.md` matches the shipped exports.

The page lists every public export with its compatibility tier. When the page and
`__all__` disagree, the page can list a removed name as Stable. It can also leave
out a name the code exports. The tests fail the build when the page and `__all__` disagree, so
a new export cannot ship without a tier.
"""

from __future__ import annotations

import inspect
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
PROVISIONAL_MODULES = tuple(
    name
    for name in MODULES
    if name.startswith("protean.port.") or name == "protean.infra"
)

# Public helper functions the port modules define for the framework's own
# modules and the built-in adapters.
# They stay out of `__all__`, and the page makes them Internal.
UNEXPORTED_HELPERS = {
    "protean.port.event_store": {"row_data"},
    "protean.port.broker": {
        "dlq_metadata",
        "failure_time",
        "newest_failure_first",
        "parse_dlq_entry",
        "require_aware_cutoff",
    },
    "protean.port.database": {"element_database"},
}

# The names `protean.infra` re-exports, as the issue that tiered the services
# decided them. `__all__` lists exactly these.
INFRA_EXPORTS = {
    "AdapterRegistry",
    "Broker",
    "Brokers",
    "Cache",
    "Caches",
    "CausationNode",
    "DAO",
    "Database",
    "Databases",
    "EventStore",
    "IntegrityReport",
    "IntegrityViolation",
    "ViolationKind",
    "brokers",
    "caches",
    "databases",
    "event_stores",
    "verify",
}

# Names outside the Port, sub-protocol, flag and record pattern that were
# decided into a port module's `__all__`.
DECIDED_PORT_EXTRAS = {
    "protean.port.broker": {"LeaseLostError"},
    "protean.port.dao": {"HoldBack"},
    "protean.port.database": {"SessionProtocol", "SchemaMigrator"},
    "protean.port.health": {"PoolStats"},
}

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

    @pytest.mark.parametrize("module_name", PROVISIONAL_MODULES)
    def test_no_port_or_infra_export_is_a_submodule(self, module_name):
        # An imported submodule is an attribute too, so a submodule name passes
        # test_every_export_is_an_attribute. `protean.fields` exports its
        # `validators` submodule on purpose, so the check covers these modules only.
        module = MODULES[module_name]
        submodules = [
            name for name in module.__all__ if inspect.ismodule(getattr(module, name))
        ]
        assert not submodules, f"{module_name}.__all__ names submodules {submodules}."

    @pytest.mark.parametrize("module_name", sorted(MODULES))
    def test_every_public_definition_is_exported(self, module_name):
        # `__all__` is opt-in. Without this check, a new Port or record left out
        # of `__all__` would ship with no tier and every test green.
        module = MODULES[module_name]
        defined = {
            name
            for name, obj in vars(module).items()
            if not name.startswith("_")
            and (inspect.isclass(obj) or inspect.isfunction(obj))
            and obj.__module__ == module_name
        }
        untiered = (
            defined - set(module.__all__) - UNEXPORTED_HELPERS.get(module_name, set())
        )
        assert not untiered, (
            f"{module_name} defines {sorted(untiered)} but leaves them out of "
            "__all__. Export them and give them a tier, or add them to "
            "UNEXPORTED_HELPERS if only built-in adapters use them."
        )

    def test_every_indexed_module_is_checked(self, index):
        stray = sorted({module for module, _ in index if module not in MODULES})
        assert not stray, (
            f"The export index has rows for {stray}, which MODULES does not check."
        )

    def test_every_tier_is_recognised(self, index):
        unknown = {tier for tier in index.values() if tier not in TIERS}
        assert not unknown, f"Unknown tier(s) in the export index: {sorted(unknown)}"

    def test_custom_field_factory_is_stable(self, index):
        # `Custom` is in `protean.fields`. test_top_level_exports_are_all_stable checks
        # only the top-level `protean` module. test_every_tier_is_recognised asserts
        # only a recognised tier. Without this test, a move to Provisional would pass.
        assert index.get(("protean.fields", "Custom")) == "Stable", (
            "`Custom` must be classified Stable in the export index."
        )

    @pytest.mark.parametrize("module_name", PROVISIONAL_MODULES)
    def test_port_and_infra_exports_are_provisional(self, index, module_name):
        # test_every_tier_is_recognised asserts only a recognised tier. Without
        # this test, a port or service name could be listed Stable or Internal.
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

    def test_provisional_modules_are_the_ports_and_infra(self):
        assert PROVISIONAL_MODULES == (
            "protean.port.event_store",
            "protean.port.broker",
            "protean.port.cache",
            "protean.port.database",
            "protean.port.dao",
            "protean.port.health",
            "protean.infra",
        )

    def test_index_covers_no_infra_submodule(self):
        # The services are imported from `protean.infra`, so they can move
        # between its submodules with no tier change.
        submodules = [name for name in MODULES if name.startswith("protean.infra.")]
        assert not submodules, f"MODULES lists infra submodules {submodules}."

    def test_infra_exports_the_decided_names(self):
        assert set(protean.infra.__all__) == INFRA_EXPORTS

    @pytest.mark.parametrize("module_name", sorted(DECIDED_PORT_EXTRAS))
    def test_decided_port_extras_are_exported(self, module_name):
        missing = DECIDED_PORT_EXTRAS[module_name] - set(MODULES[module_name].__all__)
        assert not missing, f"{module_name}.__all__ is missing {sorted(missing)}."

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


API = DOCS / "reference" / "api"
API_PORTS = API / "ports"


class TestApiPagesRenderTheContract:
    @pytest.mark.parametrize(
        ("page", "target"),
        [
            ("broker.md", "protean.port.broker.BrokerCapabilities"),
            ("database.md", "protean.port.database.DatabaseCapabilities"),
            ("cache.md", "protean.port.cache.CacheCapabilities"),
        ],
    )
    def test_port_page_renders_the_capability_flag(self, page, target):
        text = (API_PORTS / page).read_text(encoding="utf-8")
        assert f"::: {target}\n" in text, f"{page} does not render {target}"

    def test_no_separate_event_store_api_page(self):
        # The event store's records render on the port page.
        assert not (API / "event-store.md").exists()

    def test_api_pages_name_no_base_class(self):
        pattern = re.compile(r"\bBase(Provider|Broker|EventStore|Cache|DAO|Lookup)\b")
        pages = sorted(API.rglob("*.md"))
        assert pages
        hits = [
            f"{path.relative_to(DOCS)}: {match.group(0)}"
            for path in pages
            for match in pattern.finditer(path.read_text(encoding="utf-8"))
        ]
        assert not hits, f"API pages name removed base classes: {hits}"

    @pytest.mark.parametrize(
        "phrase",
        [
            "protean.testing.conformance",
            "ships publicly",
            "index test therefore does not check",
        ],
    )
    def test_page_states_no_dropped_condition(self, phrase):
        assert phrase not in PAGE.read_text(encoding="utf-8")

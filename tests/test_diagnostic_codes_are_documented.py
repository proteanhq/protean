"""Check that every ``kind="lint"`` diagnostic code has an entry in the published catalog.

Maintainers write `docs/reference/fitness-functions.md` by hand, so a rule can
reach the registry and miss the catalog. An operator looks up a `protean check`
code in that catalog. Exceptions carry the ``kind="raise"`` codes, and
`docs/reference/init-diagnostics.md` lists them.
`tests/test_init_diagnostics_are_documented.py` checks that page.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from protean.ir.diagnostics import REGISTRY

CATALOG = (
    Path(__file__).resolve().parents[1] / "docs" / "reference" / "fitness-functions.md"
)

pytestmark = pytest.mark.no_test_domain


def _lint_codes() -> set[str]:
    return {code.value for code in REGISTRY if REGISTRY[code].kind == "lint"}


def _catalogued() -> set[str]:
    return set(
        re.findall(
            r"^###\s+([A-Z][A-Z_0-9]*)",
            CATALOG.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
    )


class TestDiagnosticCodesAreDocumented:
    def test_the_catalog_is_there(self):
        assert CATALOG.is_file(), f"{CATALOG} is missing"

    def test_every_registered_code_is_catalogued(self):
        undocumented = _lint_codes() - _catalogued()

        assert not undocumented, (
            "These lint diagnostic codes are in the registry but have no `### "
            "CODE` entry in docs/reference/fitness-functions.md: "
            f"{sorted(undocumented)}. Add one under the section matching the "
            "code's category, following the Category/Level table plus "
            "**Why.**/**Fix.** shape the other entries use."
        )

    def test_the_catalog_documents_no_unregistered_code(self):
        stale = _catalogued() - _lint_codes()

        assert not stale, (
            "docs/reference/fitness-functions.md documents codes that are no "
            f"longer registered lint codes: {sorted(stale)}. Remove the entries, "
            "or restore the codes if the removal was accidental. (raise-kind "
            "codes belong in docs/reference/init-diagnostics.md.)"
        )

"""Check that every ``kind="raise"`` diagnostic code has an entry in the init-diagnostics catalog.

Maintainers write `docs/reference/init-diagnostics.md` by hand, so a coded
exception can reach the registry and miss the catalog.
`tests/test_diagnostic_codes_are_documented.py` runs the same check for the
``kind="lint"`` codes against the fitness-function catalog.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from protean.ir.diagnostics import REGISTRY

CATALOG = (
    Path(__file__).resolve().parents[1] / "docs" / "reference" / "init-diagnostics.md"
)

pytestmark = pytest.mark.no_test_domain


def _raise_codes() -> set[str]:
    return {code.value for code in REGISTRY if REGISTRY[code].kind == "raise"}


def _catalogued() -> set[str]:
    return set(
        re.findall(
            r"^###\s+([A-Z][A-Z_0-9]*)",
            CATALOG.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
    )


class TestInitDiagnosticsAreDocumented:
    def test_the_catalog_is_there(self):
        assert CATALOG.is_file(), f"{CATALOG} is missing"

    def test_there_are_raise_codes_to_document(self):
        # With no raise codes, test_every_raise_code_is_catalogued passes on any page.
        assert _raise_codes()

    def test_every_raise_code_is_catalogued(self):
        undocumented = _raise_codes() - _catalogued()

        assert not undocumented, (
            "These raise-kind diagnostic codes are in the registry but have no "
            "`### CODE` entry in docs/reference/init-diagnostics.md: "
            f"{sorted(undocumented)}. Add one under the section matching the "
            "code's category, following the Category/Level/Exception/Raised-by "
            "table plus **Why.**/**Fix.** shape the other entries use."
        )

    def test_the_catalog_documents_no_unregistered_code(self):
        stale = _catalogued() - _raise_codes()

        assert not stale, (
            "docs/reference/init-diagnostics.md documents codes that are no "
            f"longer registered raise codes: {sorted(stale)}. Remove the "
            "entries, or restore the codes if the removal was accidental. (lint "
            "codes belong in docs/reference/fitness-functions.md.)"
        )

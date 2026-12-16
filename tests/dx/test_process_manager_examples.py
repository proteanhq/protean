"""Read the info-level ``PROCESS_MANAGER_UNCLOSED`` diagnostic on each process-manager asset.

``test_asset_diagnostics.py`` holds only findings at warning level and above.
``Domain.check`` reports this diagnostic for a flow that calls
``mark_as_complete()`` without an ``end=True`` handler.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from protean import dx
from protean.domain import Domain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import DiagnosticCode
from tests.dx.support import discover_assets, load_asset

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
ASSETS_DIR = PACK_ROOT / dx.SKILLS_DIR / "process-manager" / "assets"

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the process-manager assets are executed by path",
        allow_module_level=True,
    )

ASSETS = [
    path.parent.name for path in discover_assets() if path.is_relative_to(ASSETS_DIR)
]


def test_the_asset_list_is_not_empty():
    assert len(ASSETS) >= 4


@pytest.mark.parametrize("asset", ASSETS)
def test_asset_reports_no_unclosed_process_manager(asset):
    namespace = vars(load_asset(ASSETS_DIR / asset / "domain.py"))
    domains = [value for value in namespace.values() if isinstance(value, Domain)]
    assert len(domains) == 1, f"{asset} must define exactly one Domain"
    domain = domains[0]

    report = domain.check()

    # ``check`` leaves ``diagnostics`` empty when validation fails or the IR
    # does not build, so prove both before reading the diagnostics.
    assert report["errors"] == []
    assert domain.registry.process_managers
    IRBuilder(domain).build()

    unclosed = [
        d
        for d in report["diagnostics"]
        if d["code"] == DiagnosticCode.PROCESS_MANAGER_UNCLOSED
    ]
    assert unclosed == []

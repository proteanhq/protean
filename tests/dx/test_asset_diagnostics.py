"""Run ``Domain.check`` on every DX-pack skill asset and hold its findings.

``tests/dx/test_examples.py`` proves each asset's ``domain.py`` initializes.
This test runs ``Domain.check()`` on each asset's domain and collects every
validation error and every diagnostic at level ``warning`` or ``error``. When the IR fails to build, ``check`` reports that as an error on
the ``to_ir`` element, and the test records it as ``IR_BUILD_FAILED`` for that
asset.

Four completeness codes are ignored for every asset. A teaching asset shows one
concept and is not a whole application, so an aggregate without a command
handler or an event nobody handles is expected there. Every other code must
appear on the ``ALLOWLIST`` for that asset, and the allowlist is strict: an
entry whose code no longer fires fails the test, so fixing an asset means
deleting its entry.

Some assets show a problem on purpose (the "before" side of a refactoring, an
unclosed saga, the audit skill's sample codebase). They are exempt by name.

The assets run in one child interpreter, each as its own file-backed module,
so their registrations stay out of this test process and source-reading
diagnostics can find each asset's source.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from protean import dx
from tests.dx.support import discover_assets as discover_examples

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
SKILLS_ROOT = PACK_ROOT / dx.SKILLS_DIR

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the check runner needs a real "
        "directory to execute assets by path",
        allow_module_level=True,
    )

COMPLETENESS_CODES = frozenset(
    {
        "AGGREGATE_WITHOUT_COMMAND_HANDLER",
        "PROJECTION_WITHOUT_PROJECTOR",
        "UNHANDLED_EVENT",
        "UNUSED_COMMAND",
    }
)

# Recorded, in place of the exception class name ``Domain.check`` reports as the
# error code, for a domain whose validation passes but whose IR fails to build.
IR_BUILD_FAILED = "IR_BUILD_FAILED"

# Asset folders exempt by name. Every asset file is ``domain.py``. The domain
# of ``missing_identifier`` fails its own ``init()`` on purpose.
EXEMPT_NAMES = frozenset(
    {"saga_before_unclosed", "audit_sample_codebase", "missing_identifier"}
)

# (asset path relative to the skills root, diagnostic code). Each entry is a
# finding the asset has today. Fix the asset, then delete the entry.
ALLOWLIST: frozenset[tuple[str, str]] = frozenset()


def is_exempt(path: Path) -> bool:
    """Return whether the asset shows a problem on purpose."""
    folder = path.parent.name
    return folder.endswith("_before") or folder in EXEMPT_NAMES


def discover_assets(skills_root: Path) -> list[Path]:
    """Every non-exempt example domain file under ``skills_root``, sorted."""
    return [path for path in discover_examples(skills_root) if not is_exempt(path)]


# The script the child interpreter runs.
RUNNER = Path(__file__).parent / "runners/check_assets.py"
# Assets that the tests below copy into a temporary skills tree.
DIAGNOSTIC_ASSETS = Path(__file__).parent / "diagnostic_assets"


def collect_codes(skills_root: Path, assets: list[Path], tmp_path: Path) -> dict:
    """Run ``Domain.check`` on each asset in a child interpreter.

    Returns ``{"codes": {asset: [code, ...]}, "crashes": {asset: message},
    "ir_failures": {asset: message}}``, with asset paths relative to
    ``skills_root``. An asset in ``ir_failures`` also has ``IR_BUILD_FAILED``
    among its codes.
    """
    report_path = tmp_path / "check-report.json"
    # A report left by an earlier run in the same directory must not pass
    # for this one.
    report_path.unlink(missing_ok=True)
    result = subprocess.run(
        [
            sys.executable,
            # No bytecode: the assets load as file-backed modules, and a
            # ``__pycache__`` beside them would land in the shipped pack.
            "-B",
            str(RUNNER),
            str(skills_root),
            json.dumps([str(path) for path in assets]),
            str(report_path),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert result.returncode == 0 and report_path.is_file(), (
        f"the check runner crashed before writing its report "
        f"(exit {result.returncode}):\n{result.stderr}"
    )
    return json.loads(report_path.read_text())


def evaluate(report: dict, allowlist: frozenset[tuple[str, str]]) -> list[str]:
    """Compare the collected codes with the allowlist and list the problems."""
    problems = [
        f"{asset}: could not be checked: {message}"
        for asset, message in sorted(report["crashes"].items())
    ]
    found = {
        (asset, code)
        for asset, codes in report["codes"].items()
        for code in codes
        if code not in COMPLETENESS_CODES
    }
    for asset, code in sorted(found - allowlist):
        message = f"{asset}: reports {code}, which is not on the allowlist"
        if code == IR_BUILD_FAILED:
            message += f" ({report['ir_failures'][asset]})"
        problems.append(message)
    checked = set(report["codes"])
    for asset, code in sorted(allowlist - found):
        if asset in checked:
            problems.append(
                f"{asset}: no longer reports {code}; remove ({asset!r}, {code!r}) "
                "from the allowlist"
            )
        else:
            problems.append(
                f"{asset}: is on the allowlist for {code} but was not checked; "
                "remove the entry"
            )
    return problems


def test_asset_discovery_is_not_vacuous():
    assets = discover_assets(SKILLS_ROOT)
    # A walk apart from the glob in ``discover_examples``, so a broken glob
    # shows up as a count mismatch.
    every = [
        path
        for path in SKILLS_ROOT.rglob("domain.py")
        if path.relative_to(SKILLS_ROOT).parts[1] == "assets"
        and not (
            path.relative_to(SKILLS_ROOT).parts[0] == "generate-test-scaffold"
            and path.relative_to(SKILLS_ROOT).parts[2].startswith("scaffold_")
        )
    ]
    exempt = [path for path in every if is_exempt(path)]
    assert assets, "discovered no assets under the DX pack"
    assert len(assets) == len(every) - len(exempt)
    assert exempt, "the exemption rule matched no asset"
    assert len(assets) >= 120


def test_every_asset_passes_check_or_is_allowlisted(tmp_path):
    assets = discover_assets(SKILLS_ROOT)
    report = collect_codes(SKILLS_ROOT, assets, tmp_path)

    assert len(report["codes"]) + len(report["crashes"]) == len(assets)
    problems = evaluate(report, ALLOWLIST)
    assert problems == [], "asset check findings:\n" + "\n".join(problems)


_FOREIGN_EVENT_ASSET = (DIAGNOSTIC_ASSETS / "foreign_event.py").read_text(
    encoding="utf-8"
)

_COMPLETENESS_ONLY_ASSET = (DIAGNOSTIC_ASSETS / "completeness_only.py").read_text(
    encoding="utf-8"
)


def _write_asset(root: Path, case: str, source: str) -> Path:
    case_dir = root / "skill" / "assets" / case
    case_dir.mkdir(parents=True, exist_ok=True)
    path = case_dir / "domain.py"
    path.write_text(source, encoding="utf-8")
    return path


def _check(root: Path, tmp_path: Path, allowlist=frozenset()) -> list[str]:
    report = collect_codes(root, discover_assets(root), tmp_path)
    return evaluate(report, allowlist)


def test_an_unlisted_warning_fails_and_names_asset_and_code(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "foreign", _FOREIGN_EVENT_ASSET)
    assert _check(root, tmp_path) == [
        (
            "skill/assets/foreign/domain.py: reports EVENT_HANDLER_FOREIGN_EVENT, which is "
            "not on the allowlist"
        )
    ]


_UNINDEXED_FILTER_ASSET = (DIAGNOSTIC_ASSETS / "unindexed_filter.py").read_text(
    encoding="utf-8"
)


def test_a_warning_read_from_source_is_reported(tmp_path):
    # The rule reads the repository's method body, so it only fires when the
    # asset's module source can be found during ``check``.
    root = tmp_path / "skills"
    _write_asset(root, "unindexed", _UNINDEXED_FILTER_ASSET)
    assert _check(root, tmp_path) == [
        (
            "skill/assets/unindexed/domain.py: reports UNINDEXED_FILTER_PATH, which is not "
            "on the allowlist"
        )
    ]
    # Loading an asset as a module must not leave bytecode in the skills tree.
    assert not list(root.rglob("__pycache__"))


def test_a_listed_warning_passes(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "foreign", _FOREIGN_EVENT_ASSET)
    allowlist = frozenset(
        {("skill/assets/foreign/domain.py", "EVENT_HANDLER_FOREIGN_EVENT")}
    )
    assert _check(root, tmp_path, allowlist) == []


def test_only_completeness_codes_pass_without_an_entry(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "lonely", _COMPLETENESS_ONLY_ASSET)
    report = collect_codes(root, discover_assets(root), tmp_path)
    # The completeness code really fires; the guard ignores it.
    assert report["codes"] == {
        "skill/assets/lonely/domain.py": ["AGGREGATE_WITHOUT_COMMAND_HANDLER"]
    }
    assert evaluate(report, frozenset()) == []


def test_a_listed_code_that_no_longer_fires_fails(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "lonely", _COMPLETENESS_ONLY_ASSET)
    allowlist = frozenset(
        {("skill/assets/lonely/domain.py", "EVENT_HANDLER_FOREIGN_EVENT")}
    )
    assert _check(root, tmp_path, allowlist) == [
        (
            "skill/assets/lonely/domain.py: no longer reports EVENT_HANDLER_FOREIGN_EVENT; "
            "remove ('skill/assets/lonely/domain.py', 'EVENT_HANDLER_FOREIGN_EVENT') from "
            "the allowlist"
        )
    ]


def test_a_listed_asset_that_is_gone_fails(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "lonely", _COMPLETENESS_ONLY_ASSET)
    allowlist = frozenset({("skill/assets/gone/domain.py", "UPCASTER_GAP")})
    assert _check(root, tmp_path, allowlist) == [
        (
            "skill/assets/gone/domain.py: is on the allowlist for UPCASTER_GAP but was not "
            "checked; remove the entry"
        )
    ]


@pytest.mark.parametrize(
    "name", ["thing_before", "saga_before_unclosed", "audit_sample_codebase"]
)
def test_an_exempt_asset_with_a_warning_passes(tmp_path, name):
    root = tmp_path / "skills"
    _write_asset(root, name, _FOREIGN_EVENT_ASSET)
    assert discover_assets(root) == []
    assert _check(root, tmp_path) == []


def test_an_asset_that_raises_is_reported(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "lonely", _COMPLETENESS_ONLY_ASSET)
    _write_asset(root, "broken", "raise ValueError('boom')\n")
    assert _check(root, tmp_path) == [
        "skill/assets/broken/domain.py: could not be checked: ValueError: boom"
    ]


_DUPLICATE_HANDLER_ASSET = (DIAGNOSTIC_ASSETS / "duplicate_handler.py").read_text(
    encoding="utf-8"
)


def test_a_validation_error_is_reported(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "duplicate", _DUPLICATE_HANDLER_ASSET)
    assert _check(root, tmp_path) == [
        (
            "skill/assets/duplicate/domain.py: reports IncorrectUsageError, which is not on "
            "the allowlist"
        )
    ]


_IR_FAILURE_ASSET = (DIAGNOSTIC_ASSETS / "ir_failure.py").read_text(encoding="utf-8")


def test_an_ir_build_failure_is_reported(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "unbuildable", _IR_FAILURE_ASSET)
    problems = _check(root, tmp_path)
    assert problems == [
        (
            "skill/assets/unbuildable/domain.py: reports IR_BUILD_FAILED, which is not on "
            "the allowlist (AttributeError: 'str' object has no attribute '__module__')"
        )
    ]
    allowlist = frozenset({("skill/assets/unbuildable/domain.py", IR_BUILD_FAILED)})
    assert _check(root, tmp_path, allowlist) == []


def test_an_asset_without_a_domain_is_reported(tmp_path):
    root = tmp_path / "skills"
    _write_asset(root, "plain", "x = 1\n")
    assert _check(root, tmp_path) == [
        (
            "skill/assets/plain/domain.py: could not be checked: RuntimeError: asset "
            "defines 0 Domains, not one"
        )
    ]


def test_an_asset_with_two_domains_is_reported(tmp_path):
    root = tmp_path / "skills"
    source = (
        _COMPLETENESS_ONLY_ASSET.replace("domain =", "first =") + _FOREIGN_EVENT_ASSET
    )
    _write_asset(root, "two", source)
    assert _check(root, tmp_path) == [
        (
            "skill/assets/two/domain.py: could not be checked: RuntimeError: asset "
            "defines 2 Domains, not one"
        )
    ]

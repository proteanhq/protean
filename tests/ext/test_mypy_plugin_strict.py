"""Each fixture marks its expected ``mypy --strict`` output inline.

A line ending in ``# R: <type>`` must produce that revealed type. A line ending
in ``# E: <code>`` must produce an error with that code. Any other error, or
any reveal without a marker, fails the fixture. ``strict_sample.py`` is a small
domain in the typed-annotation style and must type-check with no errors.
"""

import importlib.util
import re
import sys
from functools import lru_cache
from pathlib import Path

import pytest

from tests.support.mypy_process import run_mypy

FIXTURES_DIR = Path(__file__).parent / "fixtures"
_STRICT_CONFIG = Path(__file__).parent / "mypy_plugin_strict_config.ini"
_NO_PLUGIN_CONFIG = Path(__file__).parent / "class_form_mypy_no_plugin_config.ini"

_STRICT_FIXTURES = [
    "strict_typed_annotation.py",
    "strict_dict_annotation.py",
    "strict_base_class_params.py",
    "strict_element_types.py",
    "strict_upcaster.py",
    "strict_handle_any.py",
    "strict_queryset_self.py",
    "strict_multi_target_assignment.py",
    "strict_removed_child_methods.py",
    "strict_sample.py",
    "strict_database_model_projection.py",
]

_OUTPUT_LINE = re.compile(
    r"^(?P<file>[^:]+\.py):(?P<line>\d+): (?P<kind>error|note): (?P<message>.*)$"
)
_REVEAL = re.compile(r'Revealed type is "(?P<type>.*)"$')
_ERROR_CODE = re.compile(r"\[(?P<code>[a-z-]+)\]$")
_EXPECT_REVEAL = re.compile(r"# R: (?P<type>.+)$")
_EXPECT_ERROR = re.compile(r"# E: (?P<code>[a-z-]+)$")
# mypy qualifies class names with their module. The expectations use the bare
# class name, as the fixture writes it.
_MODULE_PREFIX = re.compile(r"\b(?:[a-z_][a-z0-9_]*\.)+(?=[A-Za-z_])")


def _normalize(revealed: str) -> str:
    return _MODULE_PREFIX.sub("", revealed)


Findings = dict[int, list[str]]


@lru_cache(maxsize=2)
def _run_mypy(config: Path = _STRICT_CONFIG) -> dict[str, tuple[Findings, Findings]]:
    """Return the reveals and errors of one strict mypy run, for each fixture."""
    result = run_mypy(
        [
            "--config-file",
            str(config),
            "--no-incremental",
            "--show-error-codes",
            "--no-error-summary",
            "--hide-error-context",
            *(str(FIXTURES_DIR / name) for name in _STRICT_FIXTURES),
        ]
    )
    stdout, stderr, status = result
    # 0 is a clean run and 1 means mypy reported errors. Anything else is a
    # crash or a bad invocation, which would otherwise read as no findings.
    assert status in (0, 1), f"mypy exited with {status}:\n{stderr}{stdout}"
    findings: dict[str, tuple[Findings, Findings]] = {
        name: ({}, {}) for name in _STRICT_FIXTURES
    }
    for raw in stdout.splitlines():
        match = _OUTPUT_LINE.match(raw)
        if match is None:
            continue
        name = Path(match["file"]).name
        assert name in findings, f"mypy reported on an unexpected file: {raw}"
        reveals, errors = findings[name]
        line = int(match["line"])
        message = match["message"]
        if match["kind"] == "note":
            reveal = _REVEAL.search(message)
            if reveal is not None:
                reveals.setdefault(line, []).append(_normalize(reveal["type"]))
            continue
        code = _ERROR_CODE.search(message)
        errors.setdefault(line, []).append(code["code"] if code else message)
    return findings


def _expectations(name: str) -> tuple[Findings, Findings]:
    reveals: Findings = {}
    errors: Findings = {}
    lines = (FIXTURES_DIR / name).read_text(encoding="utf-8").splitlines()
    for number, text in enumerate(lines, start=1):
        if (reveal := _EXPECT_REVEAL.search(text)) is not None:
            reveals[number] = [reveal["type"].strip()]
        if (error := _EXPECT_ERROR.search(text)) is not None:
            errors[number] = [error["code"]]
    return reveals, errors


@pytest.mark.parametrize(
    "fixture", _STRICT_FIXTURES, ids=[name[:-3] for name in _STRICT_FIXTURES]
)
def test_fixture_matches_its_expectations(fixture: str) -> None:
    expected_reveals, expected_errors = _expectations(fixture)
    actual_reveals, actual_errors = _run_mypy()[fixture]

    assert actual_reveals == expected_reveals
    assert actual_errors == expected_errors


@pytest.mark.parametrize(
    "fixture", _STRICT_FIXTURES, ids=[name[:-3] for name in _STRICT_FIXTURES]
)
def test_plugin_removes_only_the_errors_about_the_added_id(fixture: str) -> None:
    """Without the plugin, mypy does not know the ``id`` that Protean adds to a class."""
    _, with_plugin = _run_mypy()[fixture]
    _, without_plugin = _run_mypy(_NO_PLUGIN_CONFIG)[fixture]
    lines = (FIXTURES_DIR / fixture).read_text(encoding="utf-8").splitlines()

    assert with_plugin == {
        line: codes
        for line, codes in without_plugin.items()
        if not ("attr-defined" in codes and re.search(r"\.id\b", lines[line - 1]))
    }


def test_sample_domain_declares_no_expected_errors() -> None:
    _, expected_errors = _expectations("strict_sample.py")
    assert expected_errors == {}


def test_expectation_markers_are_found() -> None:
    """A typo in a marker pattern would match no line and make every fixture pass."""
    reveals, errors = _expectations("strict_typed_annotation.py")
    assert len(reveals) > 0
    assert len(errors) > 0


@pytest.mark.no_test_domain
def test_sample_domain_runs() -> None:
    """The sample is a working domain, so its types describe real behaviour."""
    spec = importlib.util.spec_from_file_location(
        "strict_sample", FIXTURES_DIR / "strict_sample.py"
    )
    assert spec is not None and spec.loader is not None
    sample = importlib.util.module_from_spec(spec)
    sys.modules["strict_sample"] = sample
    try:
        spec.loader.exec_module(sample)
        sample.shop.init(traverse=False)
        with sample.shop.domain_context():
            order_id = sample.place("Ada")
            order = sample.shop.repository_for(sample.Order).get(order_id)
            assert order.status == "PLACED"
            assert [item.sku for item in order.items] == ["A1"]

            summary = sample.summary_for(order_id)
            assert summary.customer == "Ada"
            assert summary.total == 10.0

            wallet = sample.Wallet.open("Ada")
            assert wallet.owner == "Ada"
            assert sample.Checkout(order, wallet)() is False
    finally:
        sys.modules.pop("strict_sample", None)

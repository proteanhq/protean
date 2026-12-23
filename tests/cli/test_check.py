import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import protean
from protean.cli import app
from protean.cli.check import (
    _element_module_map,
    _escape_annotation,
    _escape_property,
    _format_sarif,
    _print_rich,
    _resolve_sarif_location,
    _workspace_relative_uri,
)
from protean.utils import fqn
from tests.cli._envelope import assert_envelope
from tests.cli.forked_check import run_check
from tests.dx.support import discover_assets

runner = CliRunner()

# Raises a RuntimeError at import, which discovery does not wrap.
RAISING_DOMAIN = str(
    Path(__file__).resolve().parents[1] / "support/domains/test40/domain40.py"
)
RAISING_DOMAIN_ERROR = (
    "Error loading Protean domain: RuntimeError: domain40 intentionally fails to import"
)
# Raises an exception whose __str__ raises.
UNPRINTABLE_DOMAIN = str(
    Path(__file__).resolve().parents[1] / "support/domains/test42/domain42.py"
)


@pytest.mark.no_test_domain
class TestCheckCleanDomain:
    def test_rich_output_exit_code_0(self):
        result = runner.invoke(
            app,
            ["check", "-d", "tests/support/domains/test19/domain19.py:domain"],
        )
        assert result.exit_code == 0
        assert "PASS" in result.output

    def test_json_output_exit_code_0(self):
        result = runner.invoke(
            app,
            [
                "check",
                "-d",
                "tests/support/domains/test19/domain19.py:domain",
                "-f",
                "json",
            ],
        )
        assert result.exit_code == 0
        data = json.loads(result.output)
        # The shared CLI envelope: coarse status at the top, check detail under
        # ``data`` (see src/protean/cli/result.py).
        assert data["status"] == "pass"
        assert data["version"] == "0.1.0"
        assert data["data"]["counts"]["errors"] == 0


@pytest.mark.no_test_domain
class TestCheckDomainLoadFailure:
    def test_bad_domain_path(self):
        result = runner.invoke(app, ["check", "-d", "nonexistent.module"])
        assert result.exit_code != 0
        assert "Error" in result.output

    @pytest.fixture
    def raising_domain(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield RAISING_DOMAIN
        sys.path[:] = original_path
        os.chdir(cwd)

    @pytest.mark.parametrize("fmt", ["rich", "json", "sarif", "github-annotations"])
    def test_import_error_other_than_importerror_exits_2(self, raising_domain, fmt):
        result = runner.invoke(app, ["check", "-d", raising_domain, "-f", fmt])

        assert result.exit_code == 2
        assert "Traceback" not in result.stdout
        assert "Traceback" not in result.stderr
        if fmt == "json":
            env = assert_envelope(result.stdout)
            assert env["status"] == "error"
            assert RAISING_DOMAIN_ERROR in env["data"]["error"]
        else:
            assert result.stdout == ""
            assert RAISING_DOMAIN_ERROR in result.stderr

    # The fixture restores sys.path and the working directory after the load.
    @pytest.mark.usefixtures("raising_domain")
    def test_import_error_with_unprintable_message_exits_2(self):
        result = runner.invoke(app, ["check", "-d", UNPRINTABLE_DOMAIN, "-f", "json"])

        assert result.exit_code == 2
        env = assert_envelope(result.stdout)
        assert env["data"]["error"] == (
            "Error loading Protean domain: UnprintableError"
        )


@pytest.mark.no_test_domain
class TestCheckJsonStructure:
    def test_json_has_expected_keys(self):
        result = runner.invoke(
            app,
            [
                "check",
                "-d",
                "tests/support/domains/test19/domain19.py:domain",
                "-f",
                "json",
            ],
        )
        data = json.loads(result.output)
        assert set(data.keys()) == {"version", "status", "data", "diagnostics"}
        assert set(data["data"].keys()) == {"domain", "status", "errors", "counts"}
        assert set(data["data"]["counts"].keys()) == {"errors", "warnings", "infos"}


# Domain with diagnostics at multiple levels (test25)
_DIAG_DOMAIN = "tests/support/domains/test25/domain25.py:domain"
# Domain with a structural error (test26)
_ERR_DOMAIN = "tests/support/domains/test26/domain26.py:domain"
# Domain with only info-level diagnostics (test27)
_INFO_DOMAIN = "tests/support/domains/test27/domain27.py:domain"
# Domain with a deprecated aggregate (test28)
_DEPRECATED_DOMAIN = "tests/support/domains/test28/domain28.py:domain"
# Domain with a malformed (duplicate) upcaster chain (test30)
_UPCASTER_ERR_DOMAIN = "tests/support/domains/test30/domain30.py:domain"


@pytest.mark.no_test_domain
class TestCheckMalformedUpcasterChain:
    """Building a malformed upcaster chain must not crash `protean check` (#1109)."""

    def test_malformed_chain_json_reports_structured_error(self):
        result = runner.invoke(app, ["check", "-d", _UPCASTER_ERR_DOMAIN, "-f", "json"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["status"] == "fail"
        assert data["data"]["counts"]["errors"] >= 1
        upcaster_errors = [
            e for e in data["data"]["errors"] if "upcaster" in e["message"].lower()
        ]
        assert len(upcaster_errors) == 1
        assert upcaster_errors[0]["level"] == "error"

    def test_malformed_chain_rich_output_fails_without_traceback(self):
        result = runner.invoke(app, ["check", "-d", _UPCASTER_ERR_DOMAIN])
        assert result.exit_code == 1
        assert "FAIL" in result.output
        assert "Duplicate upcaster" in result.output
        assert "Traceback" not in result.output


@pytest.mark.no_test_domain
class TestCheckDeprecatedElement:
    def test_deprecated_element_in_json_output(self):
        result = runner.invoke(app, ["check", "-d", _DEPRECATED_DOMAIN, "-f", "json"])
        # Deprecation is info-level only, so the exit code is 0.
        assert result.exit_code == 0
        data = json.loads(result.output)
        deprecated = [
            d for d in data["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"
        ]
        assert len(deprecated) == 1
        diag = deprecated[0]
        assert diag["level"] == "info"
        assert "Order" in diag["element"]
        assert "0.15" in diag["message"]
        assert "1.0" in diag["message"]

    def test_deprecated_element_in_rich_output(self):
        result = runner.invoke(app, ["check", "-d", _DEPRECATED_DOMAIN])
        assert result.exit_code == 0
        assert "DEPRECATED_ELEMENT" in result.output
        assert "Order" in result.output


@pytest.mark.no_test_domain
class TestCheckRichOutput:
    def test_rich_output_with_warnings_and_info(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN],
        )
        # Warnings at the floor are a findings failure, so the exit code is 1.
        assert result.exit_code == 1
        assert "WARN" in result.output
        assert "warning(s)" in result.output
        assert "!" in result.output
        assert "info(s)" in result.output
        assert "·" in result.output

    def test_rich_output_with_errors(self):
        result = runner.invoke(
            app,
            ["check", "-d", _ERR_DOMAIN],
        )
        assert result.exit_code == 1
        assert "FAIL" in result.output
        assert "error(s)" in result.output
        assert "✗" in result.output

    def test_rich_output_info_only_shows_info_message(self):
        result = runner.invoke(
            app,
            ["check", "-d", _INFO_DOMAIN],
        )
        assert result.exit_code == 0
        assert "INFO" in result.output
        assert "All checks passed with informational findings." in result.output

    def test_rich_output_clean_domain_shows_pass_message(self):
        result = runner.invoke(
            app,
            ["check", "-d", "tests/support/domains/test19/domain19.py:domain"],
        )
        assert result.exit_code == 0
        assert "All checks passed." in result.output


@pytest.mark.no_test_domain
class TestCheckLevelFilter:
    def test_level_warning_excludes_info_in_rich_view(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "--level", "warning"],
        )
        assert "Warnings (" in result.output
        assert "Info (" not in result.output

    def test_level_error_excludes_warnings_and_info_in_rich_view(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "--level", "error"],
        )
        assert "Warnings (" not in result.output
        assert "Info (" not in result.output

    def test_level_error_does_not_print_pass_when_gating_findings_are_hidden(self):
        """test25's warnings gate the run under the default ``[lint].level="warn"``.

        ``--level=error`` hides them from the rich view. The exit code is 1 either
        way, so a PASS status line would contradict it.
        """
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "--level", "error"],
        )
        assert result.exit_code == 1
        assert "FAIL" in result.output
        assert "PASS" not in result.output

    def test_json_ignores_level_filter(self):
        filtered = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-f", "json", "--level", "error"],
        )
        unfiltered = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-f", "json"],
        )
        fdata = json.loads(filtered.output)
        # --level never filters machine output, so a consumer loses no findings.
        # SARIF and the annotations formats follow the same rule.
        assert fdata == json.loads(unfiltered.output)
        # The warnings that gate are present even though --level=error would hide
        # them in the human view.
        assert any(d["level"] == "warning" for d in fdata["diagnostics"])
        assert fdata["data"]["counts"]["warnings"] > 0

    def test_level_filter_does_not_suppress_exit_code(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-f", "json", "--level", "error"],
        )
        # test25 has warnings, so the run fails with exit 1 under any filter.
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["status"] == "fail"
        assert any(d["level"] == "warning" for d in data["diagnostics"])

    def test_level_info_shows_all(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-f", "json", "--level", "info"],
        )
        data = json.loads(result.output)
        levels = {d["level"] for d in data["diagnostics"]}
        assert "warning" in levels
        assert "info" in levels

    def test_invalid_level_exits_with_error(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "--level", "critical"],
        )
        # A bad option is a usage error (exit 2), and the message goes to stderr
        # (result.output mixes both streams in write order).
        assert result.exit_code == 2
        assert "Invalid --level" in result.output

    def test_invalid_format_exits_with_usage_error(self):
        result = runner.invoke(
            app,
            ["check", "-d", _CLEAN_DOMAIN, "-f", "xml"],
        )
        assert result.exit_code == 2
        assert "Invalid --format" in result.stderr
        assert result.stdout.strip() == ""


@pytest.mark.no_test_domain
class TestCheckQuietMode:
    """The --quiet flag shows only a summary line."""

    def test_quiet_clean_domain(self):
        result = runner.invoke(
            app,
            ["check", "-d", "tests/support/domains/test19/domain19.py:domain", "-q"],
        )
        assert result.exit_code == 0
        assert "TEST19" in result.output
        assert "pass" in result.output
        assert "errors=0" in result.output

    def test_quiet_domain_with_warnings(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-q"],
        )
        assert result.exit_code == 1
        assert "warn" in result.output

    def test_quiet_suppresses_details(self):
        result = runner.invoke(
            app,
            ["check", "-d", _DIAG_DOMAIN, "-q"],
        )
        assert "✗" not in result.output
        assert "!" not in result.output
        assert "·" not in result.output


# Domain with warnings, opting out of warning gating (level="error")
_LEVEL_ERROR_DOMAIN = "tests/support/domains/test32/domain32.py:domain"
# Info-only domain gating on info (level="info")
_LEVEL_INFO_DOMAIN = "tests/support/domains/test33/domain33.py:domain"
# Domain with an invalid [lint].level value
_LEVEL_INVALID_DOMAIN = "tests/support/domains/test34/domain34.py:domain"
# Domain with a structural error AND level="error" (error floor invariant)
_LEVEL_ERROR_WITH_ERROR_DOMAIN = "tests/support/domains/test35/domain35.py:domain"
# Domain with an error-level diagnostic and level="error"
_ERROR_DIAGNOSTIC_DOMAIN = "tests/support/domains/test43/domain43.py:domain"
# Domain with a value object that defines __post_init__
_POST_INIT_DOMAIN = "tests/support/domains/test44/domain44.py:domain"
# Domain with a value object that has list, dict and set fields
_COLLECTION_FIELDS_DOMAIN = "tests/support/domains/test45/domain45.py:domain"
# Domain with a malformed [lint].suppressions value
_BAD_SUPPRESSIONS_DOMAIN = "tests/support/domains/test36/domain36.py:domain"
# Domain with a malformed [lint] value (not a table at all)
_BAD_LINT_TABLE_DOMAIN = "tests/support/domains/test37/domain37.py:domain"


# ``--level`` filters only the display. ``[lint].level`` decides which
# severities fail CI.
@pytest.mark.no_test_domain
class TestCheckLintLevelExitCode:
    def test_default_warn_gates_warnings(self):
        result = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN])
        assert result.exit_code == 1

    def test_default_warn_info_only_exits_zero(self):
        result = runner.invoke(app, ["check", "-d", _INFO_DOMAIN])
        assert result.exit_code == 0

    def test_level_error_opts_out_of_warning_gating(self):
        result = runner.invoke(app, ["check", "-d", _LEVEL_ERROR_DOMAIN])
        assert result.exit_code == 0

    def test_level_error_still_gates_errors(self):
        result = runner.invoke(app, ["check", "-d", _LEVEL_ERROR_WITH_ERROR_DOMAIN])
        assert result.exit_code == 1

    def test_level_error_gates_an_error_level_diagnostic(self):
        result = runner.invoke(app, ["check", "-d", _ERROR_DIAGNOSTIC_DOMAIN])
        assert result.exit_code == 1
        output = result.output.replace("\n", "")
        assert "ES_APPEND_MIXED_WITH_DATABASE_WRITE" in output
        assert "AccountCommandHandler" in output
        # The diagnostic prints in the errors block, ahead of any warnings.
        code_at = output.index("ES_APPEND_MIXED_WITH_DATABASE_WRITE")
        assert output.index("Errors (1):") < code_at
        assert "Warnings" not in output[:code_at]

    def test_error_level_diagnostic_counts_as_an_error_in_json(self):
        result = runner.invoke(
            app, ["check", "-d", _ERROR_DIAGNOSTIC_DOMAIN, "-f", "json"]
        )
        assert result.exit_code == 1
        envelope = json.loads(result.output)
        assert envelope["data"]["counts"]["errors"] == 1
        assert envelope["data"]["status"] == "fail"
        assert envelope["data"]["errors"] == []
        codes = [d["code"] for d in envelope["diagnostics"] if d["level"] == "error"]
        assert codes == ["ES_APPEND_MIXED_WITH_DATABASE_WRITE"]

    def test_post_init_on_a_value_object_is_a_warning(self):
        result = runner.invoke(app, ["check", "-d", _POST_INIT_DOMAIN, "-f", "json"])
        assert result.exit_code == 1
        envelope = json.loads(result.output)
        findings = [
            d for d in envelope["diagnostics"] if d["code"] == "POST_INIT_NEVER_CALLED"
        ]
        assert [(d["level"], d["element"].rsplit(".", 1)[-1]) for d in findings] == [
            ("warning", "EmailAddress")
        ]
        assert "`__post_init__`" in findings[0]["message"]
        assert "MailEnvelope" not in result.output

    def test_collection_fields_on_a_value_object_get_no_finding(self):
        result = runner.invoke(
            app, ["check", "-d", _COLLECTION_FIELDS_DOMAIN, "-f", "json"]
        )
        findings = [
            (d["element"].rsplit(".", 1)[-1], d["code"])
            for d in json.loads(result.output)["diagnostics"]
        ]
        assert ("Shipment", "AGGREGATE_WITHOUT_COMMAND_HANDLER") in findings
        assert [f for f in findings if f[0] == "ShippingLabel"] == []

    def test_malformed_suppressions_exits_with_clean_error(self):
        """A non-integer ``[lint].suppressions`` count fails before the IR build runs.

        The message goes to stderr, and ``result.output`` mixes both streams.
        """
        result = runner.invoke(app, ["check", "-d", _BAD_SUPPRESSIONS_DOMAIN])
        assert result.exit_code == 2
        assert "[lint].suppressions" in result.output
        assert "non-negative integer" in result.output

    def test_malformed_lint_table_exits_with_clean_error(self):
        # The check runs before any key is read, so no bare AttributeError
        # reaches the user.
        result = runner.invoke(app, ["check", "-d", _BAD_LINT_TABLE_DOMAIN])
        assert result.exit_code == 2
        assert "[lint]" in result.output
        assert "must be a table" in result.output

    def test_level_info_gates_info(self):
        result = runner.invoke(app, ["check", "-d", _LEVEL_INFO_DOMAIN])
        assert result.exit_code == 1

    def test_invalid_lint_level_exits_with_error(self):
        result = runner.invoke(app, ["check", "-d", _LEVEL_INVALID_DOMAIN])
        assert result.exit_code == 2
        assert "Invalid [lint].level" in result.output


_CLEAN_DOMAIN = "tests/support/domains/test19/domain19.py:domain"
# Two bare aggregates, so one code repeats across two elements (test38).
_DEDUP_DOMAIN = "tests/support/domains/test38/domain38.py:domain"
# A published event with no external brokers gives a warning on the domain name.
# The domain name does not resolve to a source file (test39).
_DOMAIN_SCOPED_DOMAIN = "tests/support/domains/test39/domain39.py:domain"


class _EmptyRegistryDomain:
    """Stand-in for a domain with no registered elements.

    ``_format_sarif`` reads only ``domain._domain_registry._elements``, through
    ``_element_module_map``. The empty registry lets these unit tests run without
    building or activating a real ``Domain``.
    """

    class _domain_registry:
        _elements: dict = {}


@pytest.mark.no_test_domain
class TestCheckSarifOutput:
    def test_sarif_well_formed(self):
        result = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN, "-f", "sarif"])
        data = json.loads(result.output)

        assert data["version"] == "2.1.0"
        assert data["$schema"] == (
            "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
            "Schemata/sarif-schema-2.1.0.json"
        )
        run = data["runs"][0]
        driver = run["tool"]["driver"]
        assert driver["name"] == "protean"
        assert driver["version"] == protean.__version__
        assert (
            driver["informationUri"] == "https://docs.proteanhq.com/reference/cli/check"
        )

        rule_ids = {r["ruleId"] for r in run["results"]}
        assert len(rule_ids) > 0, "Expected SARIF results but got none"
        assert len(driver["rules"]) == len(rule_ids)

        # Code Scanning resolves each rule's helpUri, so it points at
        # docs.proteanhq.com. The old docs.protean.io domain is retired.
        assert len(driver["rules"]) > 0
        for descriptor in driver["rules"]:
            assert descriptor["helpUri"].startswith(
                "https://docs.proteanhq.com/reference/fitness-functions#"
            )
        descriptor_ids = {r["id"] for r in driver["rules"]}
        for res in run["results"]:
            assert res["ruleId"] in descriptor_ids

    def test_sarif_dedup_collapses_repeated_codes(self):
        # test38's two bare aggregates each emit AGGREGATE_WITHOUT_COMMAND_HANDLER.
        result = runner.invoke(app, ["check", "-d", _DEDUP_DOMAIN, "-f", "sarif"])
        run = json.loads(result.output)["runs"][0]

        code = "AGGREGATE_WITHOUT_COMMAND_HANDLER"
        repeated = [r for r in run["results"] if r["ruleId"] == code]
        # The code must actually repeat, or the dedup path is never exercised.
        assert len(repeated) == 2, "Expected the code to repeat across two elements"

        descriptors = [r for r in run["tool"]["driver"]["rules"] if r["id"] == code]
        assert len(descriptors) == 1, "Repeated code must collapse to one descriptor"
        assert (
            descriptors[0]["shortDescription"]["text"] == repeated[0]["message"]["text"]
        )

        descriptor_ids = [r["id"] for r in run["tool"]["driver"]["rules"]]
        assert len(descriptor_ids) == len(set(descriptor_ids))

    def test_sarif_empty_domain(self):
        result = runner.invoke(app, ["check", "-d", _CLEAN_DOMAIN, "-f", "sarif"])
        assert result.exit_code == 0
        run = json.loads(result.output)["runs"][0]
        assert run["results"] == []
        assert run["tool"]["driver"]["rules"] == []

    def test_sarif_diagnostics_path_has_metadata_and_safe_location(self):
        result = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN, "-f", "sarif"])
        run = json.loads(result.output)["runs"][0]
        warnings = [r for r in run["results"] if r["level"] == "warning"]
        assert len(warnings) > 0, "Expected a warning-level SARIF result"
        for res in warnings:
            locations = res["locations"]
            assert isinstance(locations, list)
            for loc in locations:
                uri = loc["physicalLocation"]["artifactLocation"]["uri"]
                assert isinstance(uri, str) and uri

        descriptors = {r["id"]: r for r in run["tool"]["driver"]["rules"]}
        rationales = [
            descriptors[r["ruleId"]]["fullDescription"]["text"] for r in warnings
        ]
        assert any(text for text in rationales), (
            "Expected a non-empty fullDescription from the rule's rationale"
        )

    def test_sarif_resolvable_element_yields_physical_location(self):
        """test28's DEPRECATED_ELEMENT points at the registered ``Order`` aggregate."""
        result = runner.invoke(app, ["check", "-d", _DEPRECATED_DOMAIN, "-f", "sarif"])
        run = json.loads(result.output)["runs"][0]
        deprecated = [r for r in run["results"] if r["ruleId"] == "DEPRECATED_ELEMENT"]
        assert len(deprecated) == 1
        loc = deprecated[0]["locations"]
        assert len(loc) == 1
        uri = loc[0]["physicalLocation"]["artifactLocation"]["uri"]
        assert uri.endswith("domain28.py")
        # GitHub Code Scanning resolves the uri against the workspace root, so it
        # must be workspace-relative, not an absolute filesystem path.
        assert not os.path.isabs(uri)
        assert not uri.startswith("/")

    def test_sarif_validator_errors_path(self):
        result = runner.invoke(
            app, ["check", "-d", _UPCASTER_ERR_DOMAIN, "-f", "sarif"]
        )
        assert result.exit_code == 1
        run = json.loads(result.output)["runs"][0]
        assert len(run["results"]) > 0, "Expected error results"
        for res in run["results"]:
            assert res["level"] == "error"
            assert res["locations"] == []
        for descriptor in run["tool"]["driver"]["rules"]:
            assert descriptor["fullDescription"]["text"] == ""
            assert descriptor["help"]["text"] == ""

    def test_sarif_level_mapping_info_becomes_note(self):
        result = runner.invoke(app, ["check", "-d", _INFO_DOMAIN, "-f", "sarif"])
        run = json.loads(result.output)["runs"][0]
        levels = {r["level"] for r in run["results"]}
        assert len(run["results"]) > 0, "Expected info-level results"
        assert "note" in levels
        assert "info" not in levels

    def test_sarif_exit_code_matches_rich(self):
        """A warning domain exits 2 under both rich and sarif.

        An unimplemented format would fall back to rich, so the test also checks
        that the output is SARIF.
        """
        rich = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN])
        sarif = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN, "-f", "sarif"])
        assert sarif.exit_code == rich.exit_code == 1
        assert json.loads(sarif.output)["version"] == "2.1.0"

    def test_sarif_ignores_level_filter(self):
        """GitHub Code Scanning reads the SARIF file, so a display --level must not strip findings."""
        unfiltered = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN, "-f", "sarif"])
        filtered = runner.invoke(
            app, ["check", "-d", _DIAG_DOMAIN, "-f", "sarif", "--level", "error"]
        )
        unfiltered_ids = {
            r["ruleId"] for r in json.loads(unfiltered.output)["runs"][0]["results"]
        }
        filtered_ids = {
            r["ruleId"] for r in json.loads(filtered.output)["runs"][0]["results"]
        }
        assert len(unfiltered_ids) > 0, "Expected findings to survive the filter"
        assert filtered_ids == unfiltered_ids

    def test_sarif_domain_scoped_diagnostic_has_no_location(self):
        result = runner.invoke(
            app, ["check", "-d", _DOMAIN_SCOPED_DOMAIN, "-f", "sarif"]
        )
        run = json.loads(result.output)["runs"][0]
        scoped = [
            r for r in run["results"] if r["ruleId"] == "PUBLISHED_NO_EXTERNAL_BROKER"
        ]
        assert len(scoped) == 1, "Expected the domain-scoped diagnostic"
        assert scoped[0]["locations"] == []

    def test_sarif_help_text_merges_suggestion_distinct_from_fix(self):
        """The fixture domains carry no diagnostic whose suggestion differs from its fix."""
        derived = _EmptyRegistryDomain()
        result = {
            "errors": [],
            "diagnostics": [
                {
                    "code": "X_RULE",
                    "element": "not.registered.Elem",
                    "level": "warning",
                    "message": "something is off",
                    "rule": {"rationale": "why", "fix": "do the fix"},
                    "suggestion": "a different suggestion",
                }
            ],
        }
        sarif = _format_sarif(result, derived)
        descriptor = sarif["runs"][0]["tool"]["driver"]["rules"][0]
        assert descriptor["help"]["text"] == "do the fix\na different suggestion"

    def test_sarif_help_text_no_duplication_when_suggestion_equals_fix(self):
        derived = _EmptyRegistryDomain()
        result = {
            "errors": [],
            "diagnostics": [
                {
                    "code": "X_RULE",
                    "element": "not.registered.Elem",
                    "level": "warning",
                    "message": "something is off",
                    "rule": {"rationale": "why", "fix": "do the fix"},
                    "suggestion": "do the fix",
                }
            ],
        }
        sarif = _format_sarif(result, derived)
        descriptor = sarif["runs"][0]["tool"]["driver"]["rules"][0]
        assert descriptor["help"]["text"] == "do the fix"

    def test_resolve_location_unknown_fqn_returns_none(self):
        # Validator errors and domain-scoped diagnostics carry an FQN that is
        # absent from the module map.
        assert _resolve_sarif_location("no.Such.Element", {}) is None

    def test_resolve_location_unresolvable_module_returns_none(self):
        assert _resolve_sarif_location("x.Y", {"x.Y": "no_such_module_zzz"}) is None

    def test_resolve_location_find_spec_error_returns_none(self, caplog):
        """find_spec raises ModuleNotFoundError when the parent package cannot be imported."""
        with caplog.at_level(logging.DEBUG, logger="protean.cli.check"):
            assert (
                _resolve_sarif_location("x.Y", {"x.Y": "no_such_parent_zzz.child"})
                is None
            )
        assert "Cannot locate module no_such_parent_zzz.child" in caplog.text

    def test_resolve_location_spec_without_origin_returns_none(self, monkeypatch):
        """A namespace package has a spec with no origin, so no location gets a null uri."""
        import importlib.util

        monkeypatch.setattr(
            importlib.util, "find_spec", lambda _m: SimpleNamespace(origin=None)
        )
        assert _resolve_sarif_location("x.Y", {"x.Y": "some_module"}) is None

    def test_element_module_map_skips_internal_elements(self):

        class _Public:
            pass

        class _Internal:
            pass

        domain = SimpleNamespace(
            _domain_registry=SimpleNamespace(
                _elements={
                    "AGGREGATE": {
                        "pub": SimpleNamespace(cls=_Public, internal=False),
                        "int": SimpleNamespace(cls=_Internal, internal=True),
                    }
                }
            )
        )
        module_map = _element_module_map(domain)
        assert fqn(_Public) in module_map
        assert fqn(_Internal) not in module_map

    def test_workspace_relative_uri_resolves_against_github_workspace(
        self, monkeypatch
    ):
        """A step that ``cd``s into a subdirectory still maps onto the checked-out repo."""
        monkeypatch.setenv("GITHUB_WORKSPACE", "/workspace/repo")
        assert (
            _workspace_relative_uri("/workspace/repo/src/protean/foo.py")
            == "src/protean/foo.py"
        )

    def test_workspace_relative_uri_falls_back_to_absolute_on_valueerror(
        self, monkeypatch
    ):
        """A path on another Windows drive has no relative form and raises ValueError."""
        monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)

        def _raise(*_a, **_k):
            raise ValueError("path on mount 'C:' can't be relative to 'D:'")

        monkeypatch.setattr(os.path, "relpath", _raise)
        assert _workspace_relative_uri("/abs/origin.py") == "/abs/origin.py"


@pytest.mark.no_test_domain
class TestCheckGithubAnnotations:
    def test_annotation_levels(self):
        result = runner.invoke(
            app, ["check", "-d", _DIAG_DOMAIN, "-f", "github-annotations"]
        )
        lines = [ln for ln in result.output.splitlines() if ln]
        assert len(lines) > 0, "Expected annotation lines"
        assert any(ln.startswith("::warning") for ln in lines)
        assert any(ln.startswith("::notice") for ln in lines)
        for ln in lines:
            assert ln.startswith(("::warning", "::notice", "::error"))

    def test_annotation_error_level(self):
        result = runner.invoke(
            app, ["check", "-d", _UPCASTER_ERR_DOMAIN, "-f", "github-annotations"]
        )
        lines = [ln for ln in result.output.splitlines() if ln]
        assert len(lines) > 0, "Expected annotation lines"
        for ln in lines:
            assert ln.startswith("::error")
            # The command head (between the two ``::``) carries no file= param.
            assert ln.split("::", 2)[1] == "error"

    def test_annotation_resolvable_element_includes_file(self):
        result = runner.invoke(
            app, ["check", "-d", _DEPRECATED_DOMAIN, "-f", "github-annotations"]
        )
        lines = [ln for ln in result.output.splitlines() if ln]
        deprecated = [ln for ln in lines if "DEPRECATED_ELEMENT" in ln]
        assert len(deprecated) == 1
        head = deprecated[0].split("::", 2)[1]
        assert " file=" in head
        assert head.startswith("notice")

    def test_annotation_empty_domain(self):
        result = runner.invoke(
            app, ["check", "-d", _CLEAN_DOMAIN, "-f", "github-annotations"]
        )
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_annotation_exit_code_matches_rich(self):
        """An unimplemented format would fall back to rich, so the test also checks for annotation lines."""
        rich = runner.invoke(app, ["check", "-d", _DIAG_DOMAIN])
        gha = runner.invoke(
            app, ["check", "-d", _DIAG_DOMAIN, "-f", "github-annotations"]
        )
        assert gha.exit_code == rich.exit_code == 1
        lines = [ln for ln in gha.output.splitlines() if ln]
        assert lines and all(ln.startswith("::") for ln in lines)

    def test_annotation_ignores_level_filter(self):
        unfiltered = runner.invoke(
            app, ["check", "-d", _DIAG_DOMAIN, "-f", "github-annotations"]
        )
        filtered = runner.invoke(
            app,
            [
                "check",
                "-d",
                _DIAG_DOMAIN,
                "-f",
                "github-annotations",
                "--level",
                "error",
            ],
        )
        unfiltered_lines = [ln for ln in unfiltered.output.splitlines() if ln]
        filtered_lines = [ln for ln in filtered.output.splitlines() if ln]
        assert len(unfiltered_lines) > 0
        assert filtered_lines == unfiltered_lines

    def test_annotation_domain_scoped_diagnostic_has_no_file(self):
        result = runner.invoke(
            app, ["check", "-d", _DOMAIN_SCOPED_DOMAIN, "-f", "github-annotations"]
        )
        lines = [ln for ln in result.output.splitlines() if ln]
        scoped = [ln for ln in lines if "PUBLISHED_NO_EXTERNAL_BROKER" in ln]
        assert len(scoped) == 1
        head = scoped[0].split("::", 2)[1]
        assert " file=" not in head
        assert head == "warning"

    def test_annotation_resolvable_element_uses_relative_file(self):
        """GitHub maps a workspace-relative file= path onto the PR diff."""
        result = runner.invoke(
            app, ["check", "-d", _DEPRECATED_DOMAIN, "-f", "github-annotations"]
        )
        line = next(
            ln for ln in result.output.splitlines() if "DEPRECATED_ELEMENT" in ln
        )
        head = line.split("::", 2)[1]
        path = head.split(" file=", 1)[1]
        assert not os.path.isabs(path)
        assert not path.startswith("/")


class TestEscapeAnnotation:
    """A fixture would need a diagnostic message that holds %, CR and LF, so these tests escape strings directly."""

    def test_percent_escaped(self):
        assert _escape_annotation("100%") == "100%25"

    def test_carriage_return_escaped(self):
        assert _escape_annotation("a\rb") == "a%0Db"

    def test_newline_escaped(self):
        assert _escape_annotation("a\nb") == "a%0Ab"

    def test_all_three(self):
        assert _escape_annotation("a%\r\nb") == "a%25%0D%0Ab"

    def test_percent_escaped_before_newline(self):
        """``%`` is replaced first, so a literal ``%0A`` becomes ``%250A`` and never ``%25%0A``."""
        assert _escape_annotation("%0A") == "%250A"
        # With \n replaced first, a real newline would become %0A and then %250A.
        assert _escape_annotation("\n") == "%0A"


class TestEscapeProperty:
    """A ``file=`` value also escapes ``:`` and ``,``, which would otherwise corrupt the annotation."""

    def test_comma_escaped(self):
        assert _escape_property("a,b") == "a%2Cb"

    def test_colon_escaped(self):
        assert _escape_property("C:/x") == "C%3A/x"

    def test_inherits_message_escapes(self):
        # Message escaping still applies, with % first.
        assert _escape_property("a%\r\nb") == "a%25%0D%0Ab"

    def test_windows_path_and_comma_together(self):
        assert (
            _escape_property("C:\\proj\\a,b\\model.py") == "C%3A\\proj\\a%2Cb\\model.py"
        )


_SKILLS_ROOT = Path(protean.__file__).parent / "dx" / "pack" / "skills"

_ONE_AGGREGATE = """
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain({args})


class {name}(Aggregate, domain=domain):
    title = String()
"""

_COMMAND_VERBS_DOMAIN = """
from protean import Aggregate, Command, Domain
from protean.fields import Identifier, String

domain = Domain(__name__)
domain.config["lint"]["command_verbs"] = {verbs!r}


class Stock(Aggregate, domain=domain):
    title = String()


class AdjustStock(Command, part_of=Stock, domain=domain):
    stock_id = Identifier(identifier=True)
"""

_BAD_COMMAND_VERBS = ["adjust", [1], [""], ["void-it"]]

DOMAINS = Path(__file__).parent / "domains"

# The script loads ``argv[1]`` under the module name that ``protean check`` gives
# it, and prints ``Domain.check(traverse=False)`` as JSON. It runs in a fresh
# interpreter, so the asset's elements are not registered a second time in the
# test process.
_CHECK_WITHOUT_TRAVERSAL = """
import importlib
import json
import sys

from protean.domain import Domain
from protean.utils.domain_discovery import prepare_import

module = importlib.import_module(prepare_import(sys.argv[1]))
(domain,) = [v for v in vars(module).values() if isinstance(v, Domain)]
print(json.dumps(domain.check(traverse=False)))
"""


def _check_in_child(*args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "PROTEAN_DOMAIN"}
    # No bytecode: the assets load as file-backed modules, and a ``__pycache__``
    # beside them would land in the shipped pack.
    return subprocess.run(
        [sys.executable, "-B", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.no_test_domain
class TestCheckCommandVerbs:
    """``[lint].command_verbs`` reaches ``protean check``."""

    def test_project_verb_clears_command_not_imperative(self, tmp_path):
        path = tmp_path / "command_verbs_ok_1872.py"
        path.write_text(_COMMAND_VERBS_DOMAIN.format(verbs=["adjust"]))

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code in (0, 1), result.output
        assert json.loads(result.stdout)["data"]["errors"] == []
        codes = [d["code"] for d in json.loads(result.stdout)["diagnostics"]]
        assert codes
        assert "COMMAND_NOT_IMPERATIVE" not in codes

    def test_without_project_verb_command_is_reported(self, tmp_path):
        path = tmp_path / "command_verbs_none_1872.py"
        path.write_text(_COMMAND_VERBS_DOMAIN.format(verbs=[]))

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code in (0, 1), result.output
        assert json.loads(result.stdout)["data"]["errors"] == []
        codes = [d["code"] for d in json.loads(result.stdout)["diagnostics"]]
        assert "COMMAND_NOT_IMPERATIVE" in codes

    def test_project_verb_in_domain_toml_clears_command_not_imperative(self, tmp_path):
        (tmp_path / "domain.toml").write_text('[lint]\ncommand_verbs = ["adjust"]\n')
        path = tmp_path / "command_verbs_toml_1872.py"
        shutil.copyfile(DOMAINS / "command_verbs_from_toml.py", path)

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code in (0, 1), result.output
        assert json.loads(result.stdout)["data"]["errors"] == []
        codes = [d["code"] for d in json.loads(result.stdout)["diagnostics"]]
        assert codes
        assert "COMMAND_NOT_IMPERATIVE" not in codes

    @pytest.mark.parametrize("index, bad", list(enumerate(_BAD_COMMAND_VERBS)))
    def test_bad_command_verbs_exit_2(self, tmp_path, index, bad):
        path = tmp_path / f"command_verbs_bad_{index}_1872.py"
        path.write_text(_COMMAND_VERBS_DOMAIN.format(verbs=bad))

        result = runner.invoke(app, ["check", "-d", str(path)])

        assert result.exit_code == 2, result.output
        output = result.output.replace("\n", "")
        assert (
            "[lint].command_verbs must be a list of non-empty words of ASCII" in output
        )


@pytest.mark.no_test_domain
class TestCheckSingleFileDomain:
    """``check`` on a file path reports, or exits with one line, never a traceback."""

    def test_module_name_root_path_is_checked_without_traversal(self, tmp_path):
        path = tmp_path / "single_file_1685.py"
        path.write_text(_ONE_AGGREGATE.format(args="__name__", name="Ledger1685"))

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code in (0, 1)
        assert "Traceback" not in result.output
        data = json.loads(result.stdout)
        assert data["data"]["domain"] == "single_file_1685"
        assert data["data"]["errors"] == []

    def test_file_root_path_still_traverses_siblings(self, tmp_path):
        path = tmp_path / "file_root_1685.py"
        path.write_text(_ONE_AGGREGATE.format(args="", name="Ledger1685b"))
        shutil.copyfile(DOMAINS / "traversal_marker.py", tmp_path / "sibling_1685.py")

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code in (0, 1)
        assert json.loads(result.stdout)["data"]["errors"] == []
        assert (tmp_path / "traversed").read_text() == "yes"

    def test_failing_ir_build_fails_the_check(self, tmp_path):
        path = tmp_path / "string_part_of_1685.py"
        shutil.copyfile(DOMAINS / "string_part_of.py", path)

        result = runner.invoke(app, ["check", "-d", str(path), "-f", "json"])

        assert result.exit_code == 1
        errors = json.loads(result.stdout)["data"]["errors"]
        assert errors == [
            {
                "code": "AttributeError",
                "element": "to_ir",
                "level": "error",
                "message": (
                    "Could not build the IR: AttributeError: 'str' object has no "
                    "attribute '__module__'"
                ),
            }
        ]

    def test_failing_ir_build_does_not_print_all_checks_passed(self, tmp_path):
        path = tmp_path / "string_part_of_rich_1685.py"
        shutil.copyfile(DOMAINS / "string_part_of.py", path)

        result = runner.invoke(app, ["check", "-d", str(path)])

        assert result.exit_code == 1
        assert "FAIL" in result.output
        assert "Could not build the IR" in result.output
        assert "All checks passed" not in result.output
        assert "Traceback" not in result.output

    def test_rich_report_prints_bracketed_messages_verbatim(self, capsys):
        # An IR-build error carries the raw exception text, which can hold a
        # token rich would read as markup and reject.
        _print_rich(
            {
                "domain": "Shop[/b]",
                "status": "fail",
                "errors": [{"message": "Could not build the IR: KeyError: '[/bold]'"}],
                "diagnostics": [
                    {"level": "warning", "code": "[x]", "message": "warn [/red]"},
                    {"level": "info", "code": "[y]", "message": "info [dim]"},
                ],
                "counts": {"errors": 1, "warnings": 1, "infos": 1},
            }
        )

        out = capsys.readouterr().out
        assert "Shop[/b]" in out
        assert "KeyError: '[/bold]'" in out
        assert "[x]: warn [/red]" in out
        assert "[y]: info [dim]" in out

    def test_sibling_that_raises_on_import_exits_with_one_line(self, tmp_path):
        path = tmp_path / "broken_sibling_1685.py"
        path.write_text(_ONE_AGGREGATE.format(args="", name="Ledger1685c"))
        (tmp_path / "explodes_1685.py").write_text(
            "raise RuntimeError('sibling exploded')\n"
        )

        result = runner.invoke(app, ["check", "-d", str(path)])

        assert result.exit_code == 2
        assert "Traceback" not in result.output
        message = " ".join(result.output.split())
        assert f"Error checking domain '{path}':" in message
        assert "sibling exploded" in message


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "asset",
    [
        "add-use-case/assets/use_case_basic/domain.py",
        "domain-service/assets/domain_service_callable/domain.py",
    ],
)
def test_asset_check_matches_check_without_traversal(asset):
    path = str(_SKILLS_ROOT / asset)

    cli = _check_in_child("-m", "protean", "check", "-d", path, "-f", "json")
    direct = _check_in_child("-c", _CHECK_WITHOUT_TRAVERSAL, path)

    assert direct.returncode == 0, direct.stderr
    assert "Traceback" not in cli.stderr
    reported = json.loads(cli.stdout)
    expected = json.loads(direct.stdout)
    assert reported["data"]["errors"] == expected["errors"]
    assert reported["diagnostics"] == expected["diagnostics"]
    assert reported["data"]["errors"] or reported["diagnostics"]


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "asset",
    [str(path.relative_to(_SKILLS_ROOT)) for path in discover_assets(_SKILLS_ROOT)],
)
def test_check_on_every_asset_exits_without_a_traceback(asset, tmp_path):
    result = run_check(_SKILLS_ROOT / asset, tmp_path)

    assert "Traceback" not in result.stderr + result.stdout
    assert result.returncode in (0, 1, 2)
    if result.returncode != 2:
        assert "diagnostics" in json.loads(result.stdout)

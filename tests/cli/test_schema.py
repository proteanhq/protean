from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from protean.cli.schema import app

runner = CliRunner()


def _minimal_ir() -> dict[str, Any]:
    return {
        "ir_version": "1.0",
        "domain": {"name": "TestDomain"},
        "checksum": "abc123",
        "elements": {},
        "clusters": {
            "test.Order": {
                "aggregate": {
                    "name": "Order",
                    "fqn": "test.Order",
                    "element_type": "AGGREGATE",
                    "fields": {
                        "id": {
                            "kind": "auto",
                            "type": "Auto",
                            "identifier": True,
                            "required": True,
                        },
                        "customer_name": {
                            "kind": "standard",
                            "type": "String",
                            "max_length": 100,
                            "required": True,
                        },
                    },
                    "identity_field": "id",
                    "options": {},
                },
                "entities": {},
                "value_objects": {},
                "commands": {},
                "events": {
                    "test.OrderPlaced": {
                        "name": "OrderPlaced",
                        "fqn": "test.OrderPlaced",
                        "element_type": "EVENT",
                        "__version__": 1,
                        "__type__": "Test.OrderPlaced.v1",
                        "part_of": "test.Order",
                        "fields": {
                            "order_id": {
                                "kind": "standard",
                                "type": "Identifier",
                                "required": True,
                            },
                        },
                    },
                },
                "command_handlers": {},
                "event_handlers": {},
                "repositories": {},
                "database_models": {},
                "application_services": {},
            },
        },
        "projections": {},
        "flows": {
            "domain_services": {},
            "process_managers": {},
            "subscribers": {},
        },
        "diagnostics": [],
    }


class TestSchemaNoArgs:
    def test_no_args_shows_help(self):
        result = runner.invoke(app)
        assert result.exit_code == 2

    def test_help_flag(self):
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "generate" in result.output
        assert "show" in result.output


class TestSchemaGenerateValidation:
    def test_no_domain_no_ir_aborts(self):
        result = runner.invoke(app, ["generate"])
        assert result.exit_code != 0
        assert "provide either --domain or --ir" in result.output

    def test_both_domain_and_ir_aborts(self):
        result = runner.invoke(app, ["generate", "--domain=x", "--ir=y"])
        assert result.exit_code != 0
        assert "mutually exclusive" in result.output


class TestSchemaGenerateFromIR:
    def test_generate_from_ir_file(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")
        output_dir = tmp_path / "output"

        result = runner.invoke(
            app,
            ["generate", f"--ir={ir_file}", f"--output={output_dir}"],
        )
        assert result.exit_code == 0
        assert "Wrote" in result.output
        assert "schema files" in result.output

        schemas_dir = output_dir / "schemas"
        assert schemas_dir.exists()

        ir_out = output_dir / "ir.json"
        assert ir_out.exists()

    def test_generate_from_nonexistent_ir_aborts(self):
        result = runner.invoke(app, ["generate", "--ir=/nonexistent/path.json"])
        # The text path keeps the shared loader's exit 1, not ir diff's 2.
        assert result.exit_code == 1
        assert "file not found or not a regular file" in result.output

    def test_generate_default_output_directory(self, tmp_path: Path, monkeypatch):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        monkeypatch.chdir(tmp_path)
        result = runner.invoke(
            app,
            ["generate", f"--ir={ir_file}"],
        )
        assert result.exit_code == 0

        assert (tmp_path / ".protean" / "schemas").exists()
        assert (tmp_path / ".protean" / "ir.json").exists()

    def test_generate_writes_valid_json_schemas(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")
        output_dir = tmp_path / "output"

        runner.invoke(
            app,
            ["generate", f"--ir={ir_file}", f"--output={output_dir}"],
        )

        schemas_dir = output_dir / "schemas"
        for json_file in schemas_dir.rglob("*.json"):
            data = json.loads(json_file.read_text(encoding="utf-8"))
            assert "$schema" in data
            assert data["type"] == "object"

    def test_generate_format_all_writes_every_format(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")
        output_dir = tmp_path / "output"

        result = runner.invoke(
            app,
            ["generate", f"--ir={ir_file}", f"--output={output_dir}", "-f", "all"],
        )
        assert result.exit_code == 0

        schemas_dir = output_dir / "schemas"
        assert list(schemas_dir.rglob("*.json"))
        assert list(schemas_dir.rglob("*.avsc"))
        assert list(schemas_dir.rglob("*.proto"))

    def test_generate_unknown_format_lists_all_as_valid(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["generate", f"--ir={ir_file}", "-f", "yaml"])
        assert result.exit_code != 0
        # 'all' is advertised alongside the writer's supported formats.
        assert "json, avro, protobuf, all" in result.output


class TestSchemaShowValidation:
    def test_no_domain_no_ir_aborts(self):
        result = runner.invoke(app, ["show", "Order"])
        assert result.exit_code != 0
        assert "provide either --domain or --ir" in result.output

    def test_both_domain_and_ir_aborts(self):
        result = runner.invoke(app, ["show", "Order", "--domain=x", "--ir=y"])
        assert result.exit_code != 0
        assert "mutually exclusive" in result.output


class TestSchemaShowLookup:
    def test_show_by_short_name(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "Order", f"--ir={ir_file}", "--raw"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["title"] == "Order"
        assert data["type"] == "object"

    def test_show_by_fqn(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "test.Order", f"--ir={ir_file}", "--raw"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["title"] == "Order"

    def test_show_event_by_name(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "OrderPlaced", f"--ir={ir_file}", "--raw"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["title"] == "OrderPlaced"
        assert data["x-protean-element-type"] == "event"

    def test_show_nonexistent_element_aborts(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "DoesNotExist", f"--ir={ir_file}"])
        assert result.exit_code != 0
        assert "not found" in result.output

    def test_show_disambiguation(self, tmp_path: Path):
        ir = _minimal_ir()
        ir["clusters"]["other.Order"] = {
            "aggregate": {
                "name": "Order",
                "fqn": "other.Order",
                "element_type": "AGGREGATE",
                "fields": {
                    "id": {
                        "kind": "auto",
                        "type": "Auto",
                        "identifier": True,
                        "required": True,
                    },
                },
                "identity_field": "id",
                "options": {},
            },
            "entities": {},
            "value_objects": {},
            "commands": {},
            "events": {},
            "command_handlers": {},
            "event_handlers": {},
            "repositories": {},
            "database_models": {},
            "application_services": {},
        }

        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(ir), encoding="utf-8")

        result = runner.invoke(app, ["show", "Order", f"--ir={ir_file}"])
        assert result.exit_code != 0
        assert "Multiple elements" in result.output
        assert "test.Order" in result.output
        assert "other.Order" in result.output

    def test_show_pretty_print_default(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "Order", f"--ir={ir_file}"])
        assert result.exit_code == 0
        assert "Order" in result.output

    def test_show_raw_is_valid_json(self, tmp_path: Path):
        ir_file = tmp_path / "test-ir.json"
        ir_file.write_text(json.dumps(_minimal_ir()), encoding="utf-8")

        result = runner.invoke(app, ["show", "Order", f"--ir={ir_file}", "--raw"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, dict)


@pytest.mark.no_test_domain
class TestLoadErrorOnStderr:
    """A domain or IR load error goes to stderr and leaves stdout empty."""

    def _write_broken_domain(self, tmp_path: Path, monkeypatch, name: str) -> str:
        (tmp_path / f"{name}.py").write_text(
            'raise RuntimeError("boom")\n', encoding="utf-8"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        return f"{name}.py"

    def test_show_raw_with_broken_domain(self, tmp_path: Path, monkeypatch):
        domain = self._write_broken_domain(tmp_path, monkeypatch, "schema_show_raises")

        result = runner.invoke(
            app, ["show", "OrderPlaced", f"--domain={domain}", "--raw"]
        )

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        assert "Error loading Protean domain: RuntimeError: boom" in " ".join(
            result.stderr.split()
        )

    def test_show_raw_with_invalid_ir_file(self, tmp_path: Path, monkeypatch):
        (tmp_path / "bad_ir.json").write_text("{not json", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        result = runner.invoke(
            app, ["show", "OrderPlaced", "--ir=bad_ir.json", "--raw"]
        )

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        assert "invalid JSON in bad_ir.json" in " ".join(result.stderr.split())

    def test_generate_with_broken_domain(self, tmp_path: Path, monkeypatch):
        domain = self._write_broken_domain(
            tmp_path, monkeypatch, "schema_generate_raises"
        )

        result = runner.invoke(
            app, ["generate", f"--domain={domain}", f"--output={tmp_path / 'out'}"]
        )

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        assert "Error loading Protean domain: RuntimeError: boom" in " ".join(
            result.stderr.split()
        )

"""Tests for ``protean new --from-model``.

The real verify imports the generated domain, and that registration would leak
into later tests. The end-to-end test runs ``protean new`` in a subprocess to keep
the import out of the test interpreter. ``test_new_generates_a_working_project.py``
runs its projects the same way.
The in-process tests stub ``run_verify`` or stop before verify runs.
"""

from __future__ import annotations

import importlib
import logging
import os
import subprocess
import sys
import textwrap

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import module_unavailable

# Each test generates its own project. The autouse test domain fixture would build
# an unrelated Domain per test.
pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

runner = CliRunner()

# The Item slice verifies green. ``tests/scaffold/test_slice_generator.py`` proves
# the same shape end to end.
_VALID_MODEL = textwrap.dedent(
    """\
    aggregate Item:
        field name: string(max_length=100)
        field quantity: integer

    command CreateItem:
        field name: string(max_length=100)
        field quantity: integer

    event ItemCreated:
        field item_id: string
        field name: string(max_length=100)
        field quantity: integer

    projection ItemSummary:
        field item_id: string(key)
        field name: string(max_length=100)

    projector ItemProjector:
        for ItemSummary
        consumes ItemCreated
    """
)


def test_from_model_builds_and_verifies_a_project(tmp_path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "new",
            "modelapp",
            "-o",
            str(out),
            "--from-model",
            str(model_file),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )

    project = out / "modelapp"
    assert completed.returncode == 0, (
        "`protean new --from-model` must build and verify a project from a valid "
        f"model:\n{completed.stdout}\n{completed.stderr}"
    )
    # The model's slice exists, so the green verdict covers the generated slice as
    # well as the base project.
    aggregate_base = project / "src/modelapp/item/aggregate_base.py"
    assert aggregate_base.is_file()
    assert (project / "src/modelapp/item/projectors.py").is_file()
    assert not (project / "src/modelapp/example").exists(), (
        "the example slice must be off, so apply's create-only writes do not "
        "collide with it"
    )
    # The model's own field types show that the pipeline rendered this model.
    aggregate_source = aggregate_base.read_text(encoding="utf-8")
    assert "name: str = field(max_length=100)" in aggregate_source, aggregate_source
    assert "quantity: int" in aggregate_source, aggregate_source
    projection_source = (project / "src/modelapp/item/projection.py").read_text(
        encoding="utf-8"
    )
    assert (
        "item_id: ItemId = field(identifier=True, max_length=36)" in projection_source
    ), projection_source
    assert "PASS" in completed.stdout, completed.stdout


@pytest.mark.parametrize(
    "exit_code, verdict",
    [(0, "PASS"), (5, "FAIL")],
    ids=["verify-passes", "verify-fails"],
)
def test_from_model_runs_the_pipeline_and_maps_the_verify_code(
    tmp_path, monkeypatch, exit_code, verdict
):
    """The real pipeline runs in-process, and the command exits with verify's code.

    The ``run_verify`` stub keeps the generated domain out of this interpreter and
    records the domain and path the command passes to verify.
    ``test_from_model_builds_and_verifies_a_project`` runs the real verify.
    """
    from protean.cli.verify import VerifyResult

    # The ``protean.cli.verify`` attribute is the re-exported command function, so
    # the test reaches the real submodule through ``sys.modules``.
    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    calls: list[tuple[str, str]] = []

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        calls.append((domain, path))
        status = "pass" if exit_code == 0 else "fail"
        return VerifyResult(
            stages={
                "init": {"status": "pass"},
                "check": {"status": "pass"},
                "tests": {"status": status},
            },
            exit_code=exit_code,
            status=status,
        )

    # ``_run_from_model`` imports ``run_verify`` at call time, so the patched module
    # attribute takes effect.
    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    project = out / "modelapp"
    assert (project / "src/modelapp/domain.py").is_file()
    assert (project / "src/modelapp/item/aggregate_base.py").is_file()
    assert (project / "src/modelapp/item/projectors.py").is_file()
    assert not (project / "src/modelapp/example").exists()
    # The project setup (uv sync, git init, pre-commit) does not run.
    assert not (project / ".git").exists()
    assert not (project / ".venv").exists()
    assert len(calls) == 1
    domain_arg, path_arg = calls[0]
    assert domain_arg.startswith(str(project / "src" / "modelapp" / "domain.py") + ":")
    assert path_arg == str(project)
    assert result.exit_code == exit_code
    assert verdict in result.output


# The aggregate slug "shared" collides with the base project's own
# ``src/<pkg>/shared/`` folder. ``apply_plan`` is create-only, so the collision
# raises ``ApplyError`` after the project directory exists.
_COLLIDING_MODEL = textwrap.dedent(
    """\
    aggregate Shared:
        field name: string(max_length=100)
        field quantity: integer

    command CreateShared:
        field name: string(max_length=100)
        field quantity: integer

    event SharedCreated:
        field shared_id: string
        field name: string(max_length=100)
        field quantity: integer

    projection SharedSummary:
        field shared_id: string(key)
        field name: string(max_length=100)

    projector SharedProjector:
        for SharedSummary
        consumes SharedCreated
    """
)


def test_parse_ok_but_slice_fails_reports_cleanly_and_leaves_the_dir(tmp_path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_COLLIDING_MODEL, encoding="utf-8")

    result = runner.invoke(
        app,
        ["new", "collideapp", "-o", str(out), "--from-model", str(model_file)],
    )

    project = out / "collideapp"
    assert result.exit_code == 1, result.output
    assert "could not build the slice from the model" in result.output
    assert "Traceback" not in result.output
    # The command has no rollback. It leaves the directory that create made on
    # purpose.
    assert project.is_dir()
    assert "was left in place" in result.output


@pytest.mark.parametrize("name", ["id", "item_id"])
def test_a_model_that_declares_the_identifier_exits_1(tmp_path, name):
    """The generator writes the aggregate's identifier, so the model declares none."""
    declared = f"    field {name}: string\n"
    model = _VALID_MODEL
    for header in ("aggregate Item:\n", "command CreateItem:\n"):
        assert header in model
        model = model.replace(header, header + declared)
    model_file = tmp_path / "model.txt"
    model_file.write_text(model, encoding="utf-8")

    result = runner.invoke(
        app,
        ["new", "idapp", "-o", str(tmp_path), "--from-model", str(model_file)],
    )

    assert result.exit_code == 1, result.output
    assert f"declares {name!r}" in result.output
    assert "item_id: ItemId = auto(identifier=True)" in result.output
    assert not (tmp_path / "idapp" / "src" / "idapp" / "item").exists()


def test_from_model_reads_the_new_projects_identity_settings(tmp_path, monkeypatch):
    """A bounded key is refused where the generated project's ids are integers."""
    new = importlib.import_module("protean.cli.new")

    real_create = new.create_project

    def create_with_integer_ids(name, folder, *args, **kwargs):
        real_create(name, folder, *args, **kwargs)
        config = tmp_path / name / "src" / name / "domain.toml"
        text = config.read_text(encoding="utf-8")
        assert 'identity_type = "string"' in text
        config.write_text(
            text.replace('identity_type = "string"', 'identity_type = "integer"'),
            encoding="utf-8",
        )

    monkeypatch.setattr(new, "create_project", create_with_integer_ids)
    model_file = tmp_path / "model.txt"
    assert "(key)" in _VALID_MODEL
    model_file.write_text(
        _VALID_MODEL.replace("(key)", "(key, max_length=64)"), encoding="utf-8"
    )

    result = runner.invoke(
        app,
        ["new", "intapp", "-o", str(tmp_path), "--from-model", str(model_file)],
    )

    assert result.exit_code == 1, result.output
    output = " ".join(result.output.split())
    assert "'integer', which takes no length. Drop max_length." in output


def test_from_model_prints_the_failure_detail_on_a_failed_verify(tmp_path, monkeypatch):
    from protean.cli.verify import VerifyResult

    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        return VerifyResult(
            stages={
                "init": {"status": "pass"},
                "check": {
                    "status": "fail",
                    "errors": [{"code": "X", "message": "a check error here"}],
                    "diagnostics": [],
                },
                "tests": {"status": "fail"},
            },
            exit_code=5,
            status="fail",
            tests_output="collected 1 item\nE   assert 1 == 2\n1 failed in 0.1s",
        )

    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code == 5, result.output
    assert "FAIL" in result.output
    # The output carries the same detail that ``protean verify`` prints.
    assert "a check error here" in result.output
    assert "1 failed in 0.1s" in result.output


def test_from_model_without_scaffold_extra_reports_actionable_error(tmp_path):
    # Parse runs first, so only a valid model reaches the copier check in create.
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    with module_unavailable("copier"):
        result = runner.invoke(
            app,
            ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
        )

    assert result.exit_code == 1
    assert 'pip install "protean[scaffold]"' in result.output
    assert not (out / "modelapp").exists()


def test_existing_target_without_force_reports_cleanly(tmp_path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    existing = out / "modelapp"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    # ``create_project`` raises ``FileExistsError``, and ``--from-model`` catches it
    # as a usage error.
    assert result.exit_code == 2, result.output
    assert "not empty" in result.output
    assert "Traceback" not in result.output
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_invalid_model_aborts_before_creating_a_directory(tmp_path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "bad.txt"
    # The parser rejects a non-indented line that is not a valid block header.
    model_file.write_text("this is not a block header\n", encoding="utf-8")

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code != 0
    assert "line 1" in result.output
    assert "malformed block header" in result.output
    assert not (out / "modelapp").exists(), (
        "an invalid model must not leave a project directory behind"
    )


def test_missing_model_file_aborts_cleanly(tmp_path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    missing = tmp_path / "nope.txt"

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(missing)],
    )

    assert result.exit_code != 0
    assert "could not read model file" in result.output
    assert "Traceback" not in result.output
    assert not (out / "modelapp").exists()


def test_non_utf8_model_file_aborts_cleanly(tmp_path):
    """The read guard catches ``UnicodeDecodeError``, which is a ``ValueError``.

    A guard that catches only ``OSError`` misses it.
    """
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    # A UTF-16 byte order mark followed by high bytes is not valid UTF-8.
    model_file.write_bytes(b"\xff\xfe\x00\x01\x80\x81")

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code != 0
    assert "could not read model file" in result.output
    assert "Traceback" not in result.output
    assert not (out / "modelapp").exists()


def test_from_model_ignores_a_stray_protean_domain_env_var(tmp_path, monkeypatch):
    from protean.cli.verify import VerifyResult

    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    # ``derive_domain`` prefers ``PROTEAN_DOMAIN`` to the path it is given. A stray
    # value would make verify initialize an unrelated domain.
    monkeypatch.setenv("PROTEAN_DOMAIN", "somewhere.else:domain")

    seen: list[str | None] = []

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        seen.append(os.environ.get("PROTEAN_DOMAIN"))
        return VerifyResult(
            stages={
                "init": {"status": "pass"},
                "check": {"status": "pass"},
                "tests": {"status": "pass"},
            },
            exit_code=0,
            status="pass",
        )

    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code == 0, result.output
    assert seen == [None]
    assert os.environ["PROTEAN_DOMAIN"] == "somewhere.else:domain"


def test_from_model_refuses_a_package_name_already_imported(tmp_path):
    """``run_verify`` imports the generated package by its dotted name.

    A package named like a module this process already imported would resolve to
    the cached module, and the verdict would describe that module.
    """
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    result = runner.invoke(
        app,
        ["new", "protean", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code == 1, result.output
    assert "has the same name as a module" in result.output
    assert "was left in place" in result.output
    assert "PASS" not in result.output
    assert (out / "protean").is_dir()


def test_from_model_reports_the_init_error_line(tmp_path, monkeypatch):
    """An init or usage failure carries its reason only on ``error_line``.

    Without that line, a failed build would print only "FAIL" and "init fail".
    """
    from protean.cli.verify import VerifyResult

    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        return VerifyResult(
            stages={
                "init": {"status": "fail"},
                "check": {"status": "skipped"},
                "tests": {"status": "skipped"},
            },
            exit_code=3,
            status="fail",
            error_line="Domain failed to initialize: boom in the domain module",
        )

    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code == 3, result.output
    assert "boom in the domain module" in result.output


def test_from_model_keeps_the_cli_log_configuration(tmp_path, monkeypatch):
    """The CLI callback configures logging for ``--log-level`` and the other log flags.

    ``--from-model`` routes logs to stderr before it imports the generated domain.
    route_logs_to_stderr would rebuild the root handlers that the callback set up.
    The command passes the callback's flag, so route_logs_to_stderr does nothing.
    """
    from protean.cli.verify import VerifyResult

    result_module = sys.modules["protean.cli.result"]
    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    routed: list[bool] = []

    def fake_route(log_already_configured: bool = False) -> None:
        routed.append(log_already_configured)

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        return VerifyResult(
            stages={
                "init": {"status": "pass"},
                "check": {"status": "pass"},
                "tests": {"status": "pass"},
            },
            exit_code=0,
            status="pass",
        )

    monkeypatch.setattr(result_module, "route_logs_to_stderr", fake_route)
    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    # ``--log-level`` configures the real root logger, so the test restores it.
    root = logging.getLogger()
    original_level, original_handlers = root.level, root.handlers[:]

    result = runner.invoke(
        app,
        [
            "--log-level",
            "DEBUG",
            "new",
            "modelapp",
            "-o",
            str(out),
            "--from-model",
            str(model_file),
        ],
    )

    root.handlers[:] = original_handlers
    root.setLevel(original_level)

    assert result.exit_code == 0, result.output
    assert routed == [True], "the callback's flag must reach route_logs_to_stderr"


def test_from_model_verifies_under_the_test_env_whatever_the_shell_exports(
    tmp_path, monkeypatch
):
    from protean.cli.verify import VerifyResult

    verify_module = sys.modules["protean.cli.verify"]

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / "model.txt"
    model_file.write_text(_VALID_MODEL, encoding="utf-8")

    monkeypatch.setenv("PROTEAN_ENV", "memory")

    seen: list[str] = []

    def fake_run_verify(domain: str, path: str, env: str) -> VerifyResult:
        seen.append(env)
        return VerifyResult(
            stages={
                "init": {"status": "pass"},
                "check": {"status": "pass"},
                "tests": {"status": "pass"},
            },
            exit_code=0,
            status="pass",
        )

    monkeypatch.setattr(verify_module, "run_verify", fake_run_verify)

    result = runner.invoke(
        app,
        ["new", "modelapp", "-o", str(out), "--from-model", str(model_file)],
    )

    assert result.exit_code == 0, result.output
    assert seen == ["test"]

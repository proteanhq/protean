"""Unit tests for the CLI helpers: optional dependencies (ADR-0029) and domain loading."""

import os
import sys
from pathlib import Path

import pytest
import typer

from protean.cli._helpers import abort_for_missing_dependency, load_domain
from tests.cli._envelope import assert_envelope
from tests.shared import module_unavailable

pytestmark = pytest.mark.no_test_domain


def test_abort_prints_hint_and_aborts_when_a_package_is_absent(capsys):
    with module_unavailable("fastapi"):
        with pytest.raises(typer.Abort):
            abort_for_missing_dependency(
                "server",
                "'protean observatory'",
                ImportError("no fastapi", name="fastapi"),
            )

    out = capsys.readouterr().out
    assert "'protean observatory'" in out
    assert "fastapi" in out
    assert 'pip install "protean[server]"' in out


def test_abort_catches_a_package_exc_name_never_reports(capsys):
    # jinja2 is part of the server extra, but a missing jinja2 surfaces via
    # starlette with exc.name=None, so an exc.name-based check would miss it.
    # find_spec catches it regardless of how the ImportError was raised.
    with module_unavailable("jinja2"):
        with pytest.raises(typer.Abort):
            abort_for_missing_dependency(
                "server", "'protean observatory'", ImportError("boom")
            )

    out = capsys.readouterr().out
    assert "jinja2" in out
    assert 'pip install "protean[server]"' in out


def test_abort_reraises_when_every_package_is_importable(capsys):
    # fastapi, uvicorn and jinja2 are installed in the test env, so this ImportError
    # means an installed package is broken, such as by an incompatible version or a
    # renamed symbol. That is a bug inside the feature. The error names the
    # installed package, so a check on the name alone would relabel it.
    exc = ImportError("cannot import name 'X' from 'fastapi'", name="fastapi")

    with pytest.raises(ImportError) as exc_info:
        abort_for_missing_dependency("server", "'protean observatory'", exc)

    assert exc_info.value is exc
    assert "pip install" not in capsys.readouterr().out


@pytest.fixture
def raising_domain(tmp_path, request):
    # A module name unique to each test, so one failed import cannot mask
    # another.
    name = f"boom_helpers_{request.node.name}"
    path = tmp_path / f"{name}.py"
    path.write_text(
        "from protean import Domain\n"
        'domain = Domain(name="Boom")\n'
        'raise RuntimeError("config missing")\n'
    )
    original_path = sys.path[:]
    cwd = Path.cwd()
    yield str(path)
    sys.path[:] = original_path
    os.chdir(cwd)
    sys.modules.pop(name, None)


def test_load_domain_reports_an_import_error_as_envelope_under_json(
    raising_domain, capsys
):
    with pytest.raises(typer.Exit) as exc_info:
        load_domain(raising_domain, as_json=True)

    assert exc_info.value.exit_code == 2
    out = capsys.readouterr().out
    # Called outside a command, nothing has routed the error log line to
    # stderr, so the envelope starts at the first brace.
    env = assert_envelope(out[out.index("{") :])
    assert env["status"] == "error"
    assert (
        "Error loading Protean domain: RuntimeError: config missing"
        in env["data"]["error"]
    )


def test_load_domain_reraises_an_import_error_without_json(raising_domain, capsys):
    with pytest.raises(RuntimeError, match="config missing"):
        load_domain(raising_domain)

    assert capsys.readouterr().out == ""

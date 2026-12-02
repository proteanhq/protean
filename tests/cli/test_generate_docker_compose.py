"""Keep the no-op ``generate docker-compose`` stub out of the CLI.

Real Dockerfile and compose generation is tracked separately.
"""

import re

from typer.testing import CliRunner

from protean.cli import app

runner = CliRunner()

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def test_generate_group_is_not_registered():
    result = runner.invoke(app, ["generate"])
    assert result.exit_code != 0
    assert "No such command 'generate'" in _ANSI_RE.sub("", result.output)


def test_generate_docker_compose_command_gone():
    result = runner.invoke(app, ["generate", "docker-compose"])
    assert result.exit_code != 0
    assert "No such command 'generate'" in _ANSI_RE.sub("", result.output)


def test_generate_absent_from_top_level_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    output = _ANSI_RE.sub("", result.output)
    # Match only the command column. The descriptions of other commands, such as
    # schema and docs, contain the word "Generate".
    assert not re.search(r"(?m)^\W*generate\b", output)


def test_generate_module_exposes_no_commands():
    # The module stays as a reserved namespace with no commands, so the no-op
    # stub cannot come back unregistered.
    import protean.cli.generate as generate_module

    assert not hasattr(generate_module, "app")
    assert not hasattr(generate_module, "docker_compose")

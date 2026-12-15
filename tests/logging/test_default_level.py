"""The default log level when no environment variable is set.

With ``PROTEAN_ENV``, ``ENV`` and ``ENVIRONMENT`` all unset, a domain logs at
INFO. Only an explicit ``development`` environment, or ``PROTEAN_LOG_LEVEL``,
selects DEBUG.
"""

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.domain.config import _find_config_file
from tests.shared import change_working_directory_to, close_support_domains

pytestmark = pytest.mark.no_test_domain

_ENV_VARS = (
    "PROTEAN_ENV",
    "ENV",
    "ENVIRONMENT",
    "PROTEAN_LOG_LEVEL",
    "PROTEAN_NO_AUTO_LOGGING",
)

# A newcomer's first script: build a domain, then catch a validation error.
SCRIPT = Path(__file__).parent / "fresh_scripts" / "quiet_first_script.py"


def _run_script(tmp_path: Path, **env_overrides: str) -> subprocess.CompletedProcess:
    """Run ``SCRIPT`` in a fresh interpreter, in a directory with no config file.

    A subprocess is needed because the test session sets ``PROTEAN_ENV=test``
    and pytest installs its own handlers on the root logger, either of which
    would hide the default under test.
    """
    assert _find_config_file(str(tmp_path)) is None
    script = tmp_path / "script.py"
    shutil.copyfile(SCRIPT, script)
    env = {k: v for k, v in os.environ.items() if k not in _ENV_VARS}
    env.update(env_overrides)
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "done"
    return result


class TestFreshScript:
    def test_unset_environment_writes_no_log_lines(self, tmp_path):
        result = _run_script(tmp_path)

        assert result.stderr == ""

    @pytest.mark.parametrize(
        "env",
        [{"PROTEAN_ENV": "development"}, {"PROTEAN_LOG_LEVEL": "DEBUG"}],
        ids=["protean_env_development", "protean_log_level_debug"],
    )
    def test_debug_lines_return_on_request(self, tmp_path, env):
        result = _run_script(tmp_path, **env)

        assert "Loaded database provider plugin: memory" in result.stderr
        assert result.stderr.count("No configuration file found in") == 1


class TestShellDefaultLevel:
    @pytest.fixture(autouse=True)
    def _restore(self, monkeypatch):
        for var in _ENV_VARS:
            monkeypatch.delenv(var, raising=False)
        original_path = sys.path[:]
        cwd = Path.cwd()
        root = logging.getLogger()
        original_handlers, original_level = root.handlers[:], root.level

        yield

        close_support_domains()
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_protean_shell_logs_at_info(self):
        pytest.importorskip("IPython")
        change_working_directory_to("test7")
        # Auto-configuration skips when the root logger has handlers, and
        # pytest adds its own.
        logging.getLogger().handlers.clear()

        result = CliRunner().invoke(app, ["shell", "--domain", "publishing7.py"])

        assert result.exit_code == 0, result.output
        assert logging.getLogger().level == logging.INFO
        assert logging.getLogger("protean").getEffectiveLevel() == logging.INFO

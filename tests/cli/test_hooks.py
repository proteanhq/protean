import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from protean.cli.hooks import (
    _build_compat_parser,
    _build_staleness_parser,
    _check_compat_single,
    _check_staleness_single,
    _git_add,
    _load_live_ir,
    _regenerate_ir,
    _resolve_domains,
    check_compat_hook,
    check_staleness_hook,
)
from protean.ir import SCHEMA_VERSION
from protean.ir.config import CompatConfig
from tests.shared import change_working_directory_to, close_support_domains


def _write_ir(directory: Path, ir_dict: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "ir.json"
    path.write_text(json.dumps(ir_dict, indent=2) + "\n", encoding="utf-8")
    return path


def _write_config(directory: Path, toml_content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.toml"
    path.write_text(toml_content, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _close_loaded_domains():
    """Close the domain each test loads, so the next load can claim its folder."""
    yield
    close_support_domains()


@pytest.fixture
def live_ir():
    """Yield the IR of the test7 domain, loaded and initialised as the CLI does it.

    The test's working directory must be ``support/domains/test7``.
    """
    from protean.ir.builder import IRBuilder
    from protean.utils.domain_discovery import derive_domain

    domain = derive_domain("publishing7.py")
    try:
        domain.init()
        yield IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestBuildStalenessParser:
    def test_domain_is_optional(self):
        parser = _build_staleness_parser()
        args = parser.parse_args([])
        assert args.domain is None

    def test_domain_short_flag(self):
        parser = _build_staleness_parser()
        args = parser.parse_args(["-d", "my_app.domain"])
        assert args.domain == "my_app.domain"

    def test_domain_long_flag(self):
        parser = _build_staleness_parser()
        args = parser.parse_args(["--domain", "my_app.domain"])
        assert args.domain == "my_app.domain"

    def test_default_dir(self):
        parser = _build_staleness_parser()
        args = parser.parse_args([])
        assert args.dir == ".protean"

    def test_custom_dir(self):
        parser = _build_staleness_parser()
        args = parser.parse_args(["--dir", "/tmp/custom"])
        assert args.dir == "/tmp/custom"

    def test_fix_flag_default_false(self):
        parser = _build_staleness_parser()
        args = parser.parse_args([])
        assert args.fix is False

    def test_fix_flag_long(self):
        parser = _build_staleness_parser()
        args = parser.parse_args(["--fix"])
        assert args.fix is True

    def test_fix_flag_short(self):
        parser = _build_staleness_parser()
        args = parser.parse_args(["-f"])
        assert args.fix is True

    def test_fix_help_advertises_canonical_output(self):
        help_text = _build_staleness_parser().format_help()
        # The help text states that ``--fix`` is safe to enable for a project that
        # commits canonical baselines.
        assert "canonical" in help_text
        assert "ir show --canonical" in help_text


@pytest.mark.no_test_domain
class TestBuildCompatParser:
    def test_domain_is_optional(self):
        parser = _build_compat_parser()
        args = parser.parse_args([])
        assert args.domain is None

    def test_domain_short_flag(self):
        parser = _build_compat_parser()
        args = parser.parse_args(["-d", "my_app.domain"])
        assert args.domain == "my_app.domain"

    def test_default_base(self):
        parser = _build_compat_parser()
        args = parser.parse_args([])
        assert args.base == "HEAD"

    def test_custom_base(self):
        parser = _build_compat_parser()
        args = parser.parse_args(["--base", "main"])
        assert args.base == "main"

    def test_default_dir(self):
        parser = _build_compat_parser()
        args = parser.parse_args([])
        assert args.dir == ".protean"

    def test_custom_dir(self):
        parser = _build_compat_parser()
        args = parser.parse_args(["--dir", "custom"])
        assert args.dir == "custom"


@pytest.mark.no_test_domain
class TestResolveDomains:
    def test_explicit_domain_arg(self):
        args = argparse.Namespace(domain="my_app.domain", dir=".protean")
        config = CompatConfig()
        result = _resolve_domains(args, config)
        assert result == [("my_app.domain", Path(".protean"))]

    def test_config_driven_domains(self):
        args = argparse.Namespace(domain=None, dir=".protean")
        config = CompatConfig(
            domains={"identity": "identity.domain", "catalog": "catalog.domain"}
        )
        result = _resolve_domains(args, config)
        assert result == [
            ("identity.domain", Path(".protean/identity")),
            ("catalog.domain", Path(".protean/catalog")),
        ]

    def test_explicit_domain_takes_precedence(self):
        args = argparse.Namespace(domain="my_app.domain", dir=".protean")
        config = CompatConfig(domains={"identity": "identity.domain"})
        result = _resolve_domains(args, config)
        assert result == [("my_app.domain", Path(".protean"))]

    def test_exits_when_no_domain_and_no_config(self):
        args = argparse.Namespace(domain=None, dir=".protean")
        config = CompatConfig()
        with pytest.raises(SystemExit) as exc_info:
            _resolve_domains(args, config)
        assert exc_info.value.code == 1


@pytest.mark.no_test_domain
class TestLoadLiveIr:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_returns_valid_ir(self):
        ir = _load_live_ir("publishing7.py")
        assert isinstance(ir, dict)
        assert "checksum" in ir

    def test_exits_on_invalid_domain(self):
        with pytest.raises(SystemExit) as exc_info:
            _load_live_ir("nonexistent_domain.py")
        assert exc_info.value.code == 1

    def test_exits_on_domain_init_error(self, monkeypatch):
        from protean.utils import domain_discovery

        class FakeDomain:
            def init(self):
                raise RuntimeError("init failed")

        monkeypatch.setattr(domain_discovery, "derive_domain", lambda _: FakeDomain())

        with pytest.raises(SystemExit) as exc_info:
            _load_live_ir("publishing7.py")
        assert exc_info.value.code == 1

    def test_exits_when_derive_domain_returns_none(self, monkeypatch):
        from protean.utils import domain_discovery

        monkeypatch.setattr(domain_discovery, "derive_domain", lambda _: None)

        with pytest.raises(SystemExit) as exc_info:
            _load_live_ir("publishing7.py")
        assert exc_info.value.code == 1


@pytest.mark.no_test_domain
class TestRegenerateIr:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_writes_ir_json(self, tmp_path):
        protean_dir = tmp_path / ".protean"
        ir = _regenerate_ir("publishing7.py", protean_dir)
        ir_path = protean_dir / "ir.json"
        assert ir_path.exists()
        stored = json.loads(ir_path.read_text(encoding="utf-8"))
        assert stored["checksum"] == ir["checksum"]

    def test_creates_directory(self, tmp_path):
        protean_dir = tmp_path / "deep" / "nested" / ".protean"
        _regenerate_ir("publishing7.py", protean_dir)
        assert (protean_dir / "ir.json").exists()

    def test_exits_when_derive_domain_returns_none(self, tmp_path, monkeypatch):
        from protean.utils import domain_discovery

        monkeypatch.setattr(domain_discovery, "derive_domain", lambda _: None)

        with pytest.raises(SystemExit):
            _regenerate_ir("publishing7.py", tmp_path / ".protean")

    def test_written_baseline_is_canonical(self, tmp_path):
        protean_dir = tmp_path / ".protean"
        ir = _regenerate_ir("publishing7.py", protean_dir)
        stored = json.loads((protean_dir / "ir.json").read_text(encoding="utf-8"))
        assert "generated_at" not in stored
        assert "generated_at" in ir

    def test_regenerated_baseline_stable_across_runs(self, tmp_path):
        dir_a = tmp_path / "a" / ".protean"
        dir_b = tmp_path / "b" / ".protean"
        _regenerate_ir("publishing7.py", dir_a)
        _regenerate_ir("publishing7.py", dir_b)
        assert (dir_a / "ir.json").read_text(encoding="utf-8") == (
            dir_b / "ir.json"
        ).read_text(encoding="utf-8")


@pytest.mark.no_test_domain
class TestGitAdd:
    def test_stages_file(self, monkeypatch):
        captured_args: list = []

        def fake_run(*args, **kwargs):
            captured_args.append(args[0])

        monkeypatch.setattr("protean.cli.hooks.subprocess.run", fake_run)
        target = Path("/some/ir.json")
        _git_add(target)

        assert len(captured_args) == 1
        assert captured_args[0] == ["git", "add", str(target)]

    def test_handles_missing_git(self, monkeypatch):
        monkeypatch.setattr(
            "protean.cli.hooks.subprocess.run",
            lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError("no git")),
        )
        _git_add(Path("/fake/path.json"))

    def test_handles_git_error(self, monkeypatch):
        def fake_run(*args, **kwargs):
            raise subprocess.CalledProcessError(1, "git add")

        monkeypatch.setattr("protean.cli.hooks.subprocess.run", fake_run)
        _git_add(Path("/fake/path.json"))


@pytest.mark.no_test_domain
class TestCheckStalenessHookFresh:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_0_when_fresh(self, live_ir):
        _write_ir(self._protean_dir, live_ir)

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

    def test_canonical_baseline_reads_as_fresh(self):
        # The staleness check ignores generated_at on both sides.
        _regenerate_ir("publishing7.py", self._protean_dir)
        stored = json.loads((self._protean_dir / "ir.json").read_text(encoding="utf-8"))
        assert "generated_at" not in stored

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0


@pytest.mark.no_test_domain
class TestCheckStalenessHookStale:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_when_stale(self):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

    def test_prints_stale_message(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old" + "0" * 58})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "stale" in captured.err.lower()

    def test_prints_checksums_when_available(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old" + "0" * 58})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "stored" in captured.err.lower()
        assert "current" in captured.err.lower()

    def test_prints_update_hint(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "protean ir show" in captured.err
        assert "--fix" in captured.err

    def test_stale_without_stored_checksum(self, capsys):
        # The current schema version takes the check past VERSION_MISMATCH to the
        # checksum comparison.
        _write_ir(self._protean_dir, {"ir_version": SCHEMA_VERSION})

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "stale" in captured.err.lower()
        assert "stored:" not in captured.err

    def test_prints_update_hint_uses_configured_dir(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert str(self._protean_dir) in captured.err


@pytest.mark.no_test_domain
class TestCheckStalenessHookNoIR:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_when_no_ir(self):
        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

    def test_prints_missing_ir_message(self, capsys):
        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "no materialized ir" in captured.err.lower()


@pytest.mark.no_test_domain
class TestCheckStalenessHookVersionMismatch:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_version_mismatch(self):
        _write_ir(
            self._protean_dir,
            {"ir_version": "0.0.9", "checksum": "sha256:whatever"},
        )
        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

    def test_prints_version_mismatch_not_missing_ir(self, capsys):
        _write_ir(
            self._protean_dir,
            {"ir_version": "0.0.9", "checksum": "sha256:whatever"},
        )
        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "version mismatch" in captured.err.lower()
        assert "0.0.9" in captured.err
        assert "no materialized ir" not in captured.err.lower()

    def test_prior_schema_version_reports_mismatch(self, capsys):
        # Schema 0.3.0 is the version before dict fields carried a value-object
        # target. A baseline at 0.3.0 reports a version mismatch. The mismatch tells
        # the user to regenerate. A STALE result would mislead.
        _write_ir(
            self._protean_dir,
            {"ir_version": "0.3.0", "checksum": "sha256:whatever"},
        )
        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                ],
            ),
            pytest.raises(SystemExit),
        ):
            check_staleness_hook()

        captured = capsys.readouterr()
        assert "version mismatch" in captured.err.lower()
        assert "0.3.0" in captured.err


@pytest.mark.no_test_domain
class TestCheckStalenessHookErrors:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_invalid_domain_without_ir(self):
        # The domain is invalid. With no ir.json, the hook takes the NO_IR path
        # before it loads the domain, so it never raises NoDomainException.
        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "nonexistent_domain.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

    def test_exits_1_on_no_domain_exception(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:abc"})

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "nonexistent_domain.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "error" in captured.err.lower()

    def test_exits_1_on_generic_exception(self, capsys):
        # A directory at ir.json makes the read raise OSError, which becomes ValueError.
        self._protean_dir.mkdir(parents=True, exist_ok=True)
        (self._protean_dir / "ir.json").mkdir()

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

    def test_exits_1_on_invalid_config(self, capsys):
        _write_config(self._protean_dir, 'staleness = "not a table"')

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "invalid" in captured.err.lower()

    def test_exits_0_when_staleness_disabled(self):
        _write_config(self._protean_dir, "[staleness]\nenabled = false\n")

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

    def test_exits_1_when_no_domain_and_no_config(self):
        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1


@pytest.mark.no_test_domain
class TestCheckStalenessHookFix:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_fix_regenerates_stale_ir(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch("protean.cli.hooks._git_add"),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

        ir_path = self._protean_dir / "ir.json"
        assert ir_path.exists()
        stored = json.loads(ir_path.read_text(encoding="utf-8"))
        assert stored["checksum"] != "sha256:old"

        captured = capsys.readouterr()
        assert "fixed" in captured.err.lower()

    def test_fix_generates_missing_ir(self, capsys):
        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch("protean.cli.hooks._git_add"),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

        ir_path = self._protean_dir / "ir.json"
        assert ir_path.exists()

    def test_fix_stages_file_with_git_add(self):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})
        staged_paths: list[Path] = []

        def capture_git_add(path: Path) -> None:
            staged_paths.append(path)

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch("protean.cli.hooks._git_add", side_effect=capture_git_add),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

        assert len(staged_paths) == 1
        assert staged_paths[0] == self._protean_dir / "ir.json"

    def test_fix_exits_1_on_regeneration_failure(self, capsys):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch(
                "protean.cli.hooks._regenerate_ir",
                side_effect=RuntimeError("build failed"),
            ),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "failed to regenerate" in captured.err.lower()

    def test_fix_skips_fresh_ir(self, live_ir):
        _write_ir(self._protean_dir, live_ir)

        staged_paths: list[Path] = []

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "-d",
                    "publishing7.py",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch(
                "protean.cli.hooks._git_add",
                side_effect=lambda p: staged_paths.append(p),
            ),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

        assert len(staged_paths) == 0


@pytest.mark.no_test_domain
class TestCheckStalenessHookMultiDomain:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_checks_all_configured_domains(self, live_ir, capsys):

        _write_config(
            self._protean_dir,
            '[domains]\npublishing = "publishing7.py"\n',
        )
        _write_ir(self._protean_dir / "publishing", live_ir)

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

    def test_reports_all_stale_domains(self, capsys):
        _write_config(
            self._protean_dir,
            '[domains]\npublishing = "publishing7.py"\n',
        )
        _write_ir(self._protean_dir / "publishing", {"checksum": "sha256:old"})

        with patch(
            "sys.argv",
            [
                "protean-check-staleness",
                "--dir",
                str(self._protean_dir),
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "publishing7.py" in captured.err

    def test_fix_with_multi_domain(self, capsys):
        _write_config(
            self._protean_dir,
            '[domains]\npublishing = "publishing7.py"\n',
        )
        _write_ir(self._protean_dir / "publishing", {"checksum": "sha256:old"})

        with (
            patch(
                "sys.argv",
                [
                    "protean-check-staleness",
                    "--dir",
                    str(self._protean_dir),
                    "--fix",
                ],
            ),
            patch("protean.cli.hooks._git_add"),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_staleness_hook()
            assert exc_info.value.code == 0

        ir_path = self._protean_dir / "publishing" / "ir.json"
        assert ir_path.exists()
        stored = json.loads(ir_path.read_text(encoding="utf-8"))
        assert stored["checksum"] != "sha256:old"


@pytest.mark.no_test_domain
class TestCheckStalenessSingle:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_returns_true_when_fresh(self, live_ir):
        _write_ir(self._protean_dir, live_ir)
        config = CompatConfig()
        assert (
            _check_staleness_single(
                "publishing7.py", self._protean_dir, fix=False, config=config
            )
            is True
        )

    def test_returns_false_when_stale(self):
        _write_ir(self._protean_dir, {"checksum": "sha256:old"})
        config = CompatConfig()
        assert (
            _check_staleness_single(
                "publishing7.py", self._protean_dir, fix=False, config=config
            )
            is False
        )

    def test_returns_false_on_no_domain(self):
        _write_ir(self._protean_dir, {"checksum": "sha256:abc"})
        config = CompatConfig()
        assert (
            _check_staleness_single(
                "nonexistent_domain.py", self._protean_dir, fix=False, config=config
            )
            is False
        )

    def test_returns_false_on_generic_error(self):
        self._protean_dir.mkdir(parents=True, exist_ok=True)
        # A directory at ir.json makes the read fail.
        (self._protean_dir / "ir.json").mkdir()
        config = CompatConfig()
        assert (
            _check_staleness_single(
                "publishing7.py", self._protean_dir, fix=False, config=config
            )
            is False
        )


@pytest.mark.no_test_domain
class TestCheckCompatHookNoBreaking:
    @pytest.fixture(autouse=True)
    def _setup(self):
        self._original_path = sys.path[:]
        self._cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = self._original_path
        os.chdir(self._cwd)

    def test_exits_0_when_no_changes(self, live_ir):

        with patch("protean.ir.git.load_ir_from_commit", return_value=live_ir):
            with patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "publishing7.py",
                    "--base",
                    "HEAD",
                ],
            ):
                with pytest.raises(SystemExit) as exc_info:
                    check_compat_hook()
                assert exc_info.value.code == 0


@pytest.mark.no_test_domain
class TestCheckCompatHookBreaking:
    @pytest.fixture(autouse=True)
    def _setup(self):
        self._original_path = sys.path[:]
        self._cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = self._original_path
        os.chdir(self._cwd)

    def test_exits_1_when_breaking_changes(self, live_ir, capsys):

        # The baseline gains a required field, so the live domain appears to have
        # removed it.
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline"
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "default": None,
                "unique": False,
                "identifier": False,
            }
            break

        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            with patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "publishing7.py",
                    "--base",
                    "HEAD",
                ],
            ):
                with pytest.raises(SystemExit) as exc_info:
                    check_compat_hook()
                assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "breaking" in captured.err.lower()

    def test_exits_1_when_baseline_holds_a_numeric_removal_version(
        self, live_ir, capsys
    ):
        baseline_ir = json.loads(json.dumps(live_ir))
        assert len(baseline_ir["clusters"]) > 0
        cluster = next(iter(baseline_ir["clusters"].values()))
        cluster["aggregate"]["fields"]["legacy"] = {
            "kind": "standard",
            "type": "String",
            "deprecated": {"since": "0.15", "removal": 0.2},
        }

        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            with patch(
                "sys.argv",
                ["protean-check-compat", "-d", "publishing7.py", "--base", "HEAD"],
            ):
                with pytest.raises(SystemExit) as exc_info:
                    check_compat_hook()
                assert exc_info.value.code == 1

        assert "The `removal` version of field 'legacy'" in capsys.readouterr().err


@pytest.mark.no_test_domain
class TestCheckCompatHookErrors:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_git_error(self):
        with patch(
            "sys.argv",
            [
                "protean-check-compat",
                "-d",
                "publishing7.py",
                "--base",
                "nonexistent_commit_abc123",
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
            assert exc_info.value.code == 1

    def test_exits_1_on_invalid_domain(self):
        with (
            patch(
                "protean.ir.git.load_ir_from_commit",
                return_value={"checksum": "sha256:abc"},
            ),
            patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "nonexistent_domain.py",
                ],
            ),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
            assert exc_info.value.code == 1

    def test_exits_0_on_non_breaking_changes(self, live_ir):

        # The baseline drops an optional field, so the live domain appears to add it.
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:stripped_baseline"
        for cluster in baseline_ir.get("clusters", {}).values():
            fields = cluster["aggregate"]["fields"]
            for field_name, field_info in list(fields.items()):
                if not field_info.get("identifier") and not field_info.get("required"):
                    del fields[field_name]
                    break
            break

        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            with patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "publishing7.py",
                ],
            ):
                with pytest.raises(SystemExit) as exc_info:
                    check_compat_hook()
                assert exc_info.value.code == 0

    def test_exits_1_on_invalid_config(self, capsys):
        with (
            patch(
                "protean.ir.config.load_config",
                side_effect=ValueError("bad config"),
            ),
            patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "publishing7.py",
                ],
            ),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "invalid" in captured.err.lower()

    def test_exits_0_when_strictness_off(self):
        with (
            patch(
                "protean.ir.config.load_config",
                return_value=CompatConfig(strictness="off"),
            ),
            patch(
                "sys.argv",
                [
                    "protean-check-compat",
                    "-d",
                    "publishing7.py",
                ],
            ),
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
            assert exc_info.value.code == 0

    def test_exits_1_when_no_domain_and_no_config(self):
        with patch(
            "sys.argv",
            [
                "protean-check-compat",
            ],
        ):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
            assert exc_info.value.code == 1


@pytest.mark.no_test_domain
class TestCheckCompatHookMultiDomain:
    @pytest.fixture(autouse=True)
    def _setup(self):
        self._original_path = sys.path[:]
        self._cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = self._original_path
        os.chdir(self._cwd)

    def test_multi_domain_checks_all(self, live_ir):

        with patch("protean.ir.git.load_ir_from_commit", return_value=live_ir):
            with patch(
                "protean.ir.config.load_config",
                return_value=CompatConfig(
                    domains={"publishing": "publishing7.py"},
                ),
            ):
                with patch(
                    "sys.argv",
                    [
                        "protean-check-compat",
                        "--base",
                        "HEAD",
                    ],
                ):
                    with pytest.raises(SystemExit) as exc_info:
                        check_compat_hook()
                    assert exc_info.value.code == 0


_DUE = {"since": "2.0", "removal": "2.3"}

# Each file names the release that the removal is due in.
_VERSION_SOURCES = {
    "pyproject.toml": '[project]\nname = "shop"\nversion = "2.3"\n',
    ".protean/config.toml": (
        'current_version = "2.3"\ncurrent-version = "2.3"\n'
        '[compatibility]\ncurrent_version = "2.3"\ncurrent-version = "2.3"\n'
    ),
}

_CHILD_SECTIONS = {
    "entity": "entities",
    "value object": "value_objects",
    "command": "commands",
    "database model": "database_models",
}


def _add_deprecated(ir: dict, kind: str) -> dict:
    """Return a copy of *ir* that also holds one deprecated field or element."""
    baseline = json.loads(json.dumps(ir))
    assert len(baseline["clusters"]) > 0
    cluster = next(iter(baseline["clusters"].values()))
    if kind == "field":
        cluster["aggregate"]["fields"]["legacy"] = {
            "kind": "standard",
            "type": "String",
            "deprecated": _DUE,
        }
        return baseline
    entry = {"element_type": "ELEMENT", "fields": {}, "deprecated": _DUE}
    if kind in _CHILD_SECTIONS:
        cluster[_CHILD_SECTIONS[kind]]["app.Legacy"] = entry
        return baseline
    if kind == "aggregate":
        baseline["clusters"]["app.Legacy"] = {"aggregate": entry}
        return baseline
    if kind == "projection":
        baseline["projections"]["app.Legacy"] = {"projection": entry}
        return baseline
    cluster["events"]["app.Legacy"] = {
        "__type__": "Test.Legacy.v1",
        "element_type": "EVENT",
        "fields": {},
        "fqn": "app.Legacy",
        "deprecated": _DUE,
    }
    if kind == "published event":
        baseline["contracts"]["events"].append(
            {"fqn": "app.Legacy", "type": "Test.Legacy.v1", "deprecated": _DUE}
        )
    return baseline


@pytest.mark.no_test_domain
class TestCheckCompatHookCurrentVersion:
    @pytest.fixture(autouse=True)
    def _setup(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    @staticmethod
    def _exit_code(*options: str) -> int | str | None:
        with patch("sys.argv", ["protean-check-compat", *options]):
            with pytest.raises(SystemExit) as exc_info:
                check_compat_hook()
        return exc_info.value.code

    @pytest.mark.parametrize(
        "kind",
        [
            *("field", "event", "published event"),
            *("aggregate", "projection", *_CHILD_SECTIONS),
        ],
    )
    @pytest.mark.parametrize(
        ("options", "exit_code"),
        [
            (("--current-version", "2.3"), 0),
            (("--current-version", "2.2"), 1),
            (("--current-version", ""), 1),
            (("--current-version", " "), 1),
            ((), 1),
        ],
    )
    def test_a_deprecated_removal_is_rated_by_the_version(
        self, live_ir, capsys, kind, options, exit_code
    ):
        baseline = _add_deprecated(live_ir, kind)
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline):
            assert self._exit_code("-d", "publishing7.py", *options) == exit_code
        err = capsys.readouterr().err
        names_option = exit_code == 1 and "2.2" not in options
        assert ("--current-version" in err) == names_option

    @pytest.mark.parametrize(("version", "exit_code"), [("2.3", 0), ("2.2", 1)])
    def test_the_version_applies_to_every_configured_domain(
        self, live_ir, tmp_path, capsys, version, exit_code
    ):
        _write_config(
            tmp_path,
            '[domains]\nfirst = "first.domain"\nsecond = "second.domain"\n',
        )
        baseline = _add_deprecated(live_ir, "field")
        with (
            patch("protean.ir.git.load_ir_from_commit", return_value=baseline),
            patch("protean.cli.hooks._load_live_ir", return_value=live_ir),
        ):
            code = self._exit_code("--dir", str(tmp_path), "--current-version", version)
        assert code == exit_code
        err = capsys.readouterr().err
        for module in ("first.domain", "second.domain"):
            assert (f"detected for {module}" in err) == (exit_code == 1)

    @pytest.mark.parametrize("source", list(_VERSION_SOURCES))
    def test_a_version_in_a_file_is_ignored(self, live_ir, tmp_path, source):
        # monkeypatch.chdir would return to test7 after _setup has left it.
        os.chdir(tmp_path)
        path = tmp_path / source
        path.parent.mkdir(exist_ok=True)
        path.write_text(_VERSION_SOURCES[source], encoding="utf-8")
        baseline = _add_deprecated(live_ir, "field")
        with (
            patch("protean.ir.git.load_ir_from_commit", return_value=baseline),
            patch("protean.cli.hooks._load_live_ir", return_value=live_ir),
        ):
            assert self._exit_code("-d", "shop.domain") == 1
            due = self._exit_code("-d", "shop.domain", "--current-version", "2.3")
        assert due == 0

    def test_a_removed_entry_that_is_not_an_object_fails_the_check(
        self, live_ir, capsys
    ):
        baseline = _add_deprecated(live_ir, "command")
        cluster = next(iter(baseline["clusters"].values()))
        cluster["commands"]["app.Legacy"] = "x"
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline):
            assert self._exit_code("-d", "publishing7.py") == 1
        assert "The entry of COMMAND 'app.Legacy' in the left IR" in (
            capsys.readouterr().err
        )

    def test_warn_prints_the_removal_and_passes(self, live_ir, tmp_path, capsys):
        _write_config(tmp_path, '[compatibility]\nstrictness = "warn"\n')
        baseline = _add_deprecated(live_ir, "field")
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline):
            code = self._exit_code(
                *("-d", "publishing7.py", "--dir", str(tmp_path)),
                *("--current-version", "2.2"),
            )
        assert code == 0
        assert "Field 'legacy' removed" in capsys.readouterr().err


@pytest.mark.no_test_domain
class TestCheckCompatSingle:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_returns_false_on_git_error(self, capsys):
        config = CompatConfig()
        result = _check_compat_single(
            "publishing7.py",
            Path(".protean"),
            base="nonexistent_commit_abc123",
            config=config,
        )
        assert result is False
        captured = capsys.readouterr()
        assert "error" in captured.err.lower()

    @pytest.mark.parametrize("strictness", ["strict", "warn"])
    def test_returns_false_on_removal_version_written_as_a_number(
        self, live_ir, capsys, strictness
    ):
        baseline_ir = json.loads(json.dumps(live_ir))
        assert len(baseline_ir["clusters"]) > 0
        cluster = next(iter(baseline_ir["clusters"].values()))
        aggregate_fqn = cluster["aggregate"]["fqn"]
        cluster["aggregate"]["fields"]["legacy"] = {
            "kind": "standard",
            "type": "String",
            "deprecated": {"since": "0.15", "removal": 0.2},
        }

        config = CompatConfig(strictness=strictness)
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            result = _check_compat_single(
                "publishing7.py",
                Path(".protean"),
                base="HEAD",
                config=config,
            )

        assert result is False
        err = capsys.readouterr().err
        assert "Error comparing IR for publishing7.py" in err
        assert (
            f"field 'legacy' of AGGREGATE '{aggregate_fqn}' in the left IR is 0.2"
        ) in err
        assert '"removal": "0.20"' in err
        assert "Fix .protean/ir.json at HEAD by hand, or regenerate it." in err

    def test_warn_mode_returns_true_for_breaking(self, live_ir, capsys):
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified"
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["extra_field"] = {
                "type": "String",
                "required": True,
                "default": None,
                "unique": False,
                "identifier": False,
            }
            break

        config = CompatConfig(strictness="warn")
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            result = _check_compat_single(
                "publishing7.py",
                Path(".protean"),
                base="HEAD",
                config=config,
            )
        assert result is True
        captured = capsys.readouterr()
        assert "warn" in captured.err.lower()

    def test_exclude_filters_breaking_changes(self, live_ir):
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified"

        first_fqn = next(iter(baseline_ir.get("clusters", {})))
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["excluded_field"] = {
                "type": "String",
                "required": True,
                "default": None,
                "unique": False,
                "identifier": False,
            }
            break

        config = CompatConfig(exclude=(first_fqn,))
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            result = _check_compat_single(
                "publishing7.py",
                Path(".protean"),
                base="HEAD",
                config=config,
            )
        assert result is True

    def test_returns_true_on_non_breaking_changes(self, live_ir):
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified"
        # The baseline drops optional fields, so the live domain appears to add them.
        for cluster in baseline_ir.get("clusters", {}).values():
            fields = cluster["aggregate"]["fields"]
            for field_name, field_info in list(fields.items()):
                if not field_info.get("identifier") and not field_info.get("required"):
                    del fields[field_name]
                    break
            break

        config = CompatConfig()
        with patch("protean.ir.git.load_ir_from_commit", return_value=baseline_ir):
            result = _check_compat_single(
                "publishing7.py",
                Path(".protean"),
                base="HEAD",
                config=config,
            )
        assert result is True


@pytest.mark.no_test_domain
class TestConfigDomainsParsing:
    def test_empty_domains_by_default(self):
        config = CompatConfig()
        assert config.domains == {}

    def test_domains_from_dict(self):
        config = CompatConfig(domains={"identity": "identity.domain"})
        assert config.domains == {"identity": "identity.domain"}

    def test_invalid_domains_type(self):
        with pytest.raises(ValueError, match="domains must be a mapping"):
            CompatConfig(domains="not a dict")  # type: ignore[arg-type]

    def test_domains_from_config_file(self, tmp_path):
        from protean.ir.config import load_config

        _write_config(
            tmp_path,
            '[domains]\nidentity = "identity.domain"\ncatalog = "catalog.domain"\n',
        )
        config = load_config(tmp_path)
        assert config.domains == {
            "identity": "identity.domain",
            "catalog": "catalog.domain",
        }

    def test_invalid_domains_values(self, tmp_path):
        from protean.ir.config import load_config

        _write_config(tmp_path, "[domains]\nidentity = 42\n")
        with pytest.raises(ValueError, match="string key-value"):
            load_config(tmp_path)

    def test_invalid_domains_table_type(self, tmp_path):
        from protean.ir.config import load_config

        _write_config(tmp_path, 'domains = "not a table"\n')
        with pytest.raises(ValueError, match="domains must be a TOML table"):
            load_config(tmp_path)


NOISY_HOOK_DOMAIN = Path(__file__).parent / "domains" / "noisy_hook.py"


@pytest.mark.no_test_domain
class TestHooksKeepTheModuleOutputOffStdout:
    """Each test writes its module under a name no other test uses.

    A module imports once per process, so a reused name would print nothing.
    """

    @pytest.fixture
    def noisy_module(self, tmp_path, monkeypatch):
        created = []

        def write(module_name):
            path = tmp_path / f"{module_name}.py"
            shutil.copyfile(NOISY_HOOK_DOMAIN, path)
            created.append(module_name)
            return str(path)

        monkeypatch.syspath_prepend(str(tmp_path))
        yield write
        for module_name in created:
            for key in [
                k
                for k in sys.modules
                if k == module_name or k.endswith(f".{module_name}")
            ]:
                del sys.modules[key]

    def test_load_live_ir(self, noisy_module, capsys):
        path = noisy_module("noisy_hook_live_ir_2103")

        assert _load_live_ir(path)["domain"]["name"] == "NoisyHook"

        captured = capsys.readouterr()
        assert "LOADING" not in captured.out
        assert "LOADING" in captured.err

    def test_regenerate_ir(self, noisy_module, tmp_path, capsys):
        path = noisy_module("noisy_hook_regenerate_2103")

        _regenerate_ir(path, tmp_path / ".protean")

        assert (tmp_path / ".protean" / "ir.json").is_file()
        captured = capsys.readouterr()
        assert "LOADING" not in captured.out
        assert "LOADING" in captured.err

    def test_check_staleness_single(self, noisy_module, tmp_path, capsys):
        path = noisy_module("noisy_hook_staleness_2103")
        # A baseline with a wrong checksum makes check_staleness load the domain.
        _write_ir(
            tmp_path / ".protean",
            {"ir_version": SCHEMA_VERSION, "checksum": "sha256:stale"},
        )

        ok = _check_staleness_single(
            path, tmp_path / ".protean", fix=False, config=CompatConfig()
        )

        assert ok is False
        captured = capsys.readouterr()
        assert "IR is stale" in captured.err
        assert "LOADING" not in captured.out
        assert "LOADING" in captured.err

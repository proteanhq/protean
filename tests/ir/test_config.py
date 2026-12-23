import dataclasses
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean._deprecation import RemovedInProtean021Warning
from protean.cli import app
from protean.ir.config import (
    CompatConfig,
    _parse_config,
    load_config,
)
from tests.ir.support.git_repo import commit_ir
from tests.shared import change_working_directory_to, close_support_domains

pytestmark = pytest.mark.usefixtures("isolated_git")

runner = CliRunner()


@pytest.fixture(autouse=True)
def close_test7_domains():
    """Close each domain under ``support/domains`` a test or a CLI call left open.

    The test7 classes take their domain from the folder, so an open domain
    keeps them, and the next test that loads test7 raises.
    """
    yield
    close_support_domains()


def _write_config(directory: Path, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.toml"
    path.write_text(content, encoding="utf-8")
    return path


def _write_ir(directory: Path, ir_dict: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "ir.json"
    path.write_text(json.dumps(ir_dict, indent=2), encoding="utf-8")
    return path


_TEST7_DOMAIN = str(
    Path(__file__).parent.parent / "support" / "domains" / "test7" / "publishing7.py"
)


def _run_compat_hook(monkeypatch, repo: Path, baseline_ir: dict) -> int:
    from protean.cli.hooks import check_compat_hook

    commit_ir(repo, baseline_ir)
    os.chdir(repo)
    monkeypatch.setattr(
        sys,
        "argv",
        ["protean-check-compat", "-d", _TEST7_DOMAIN, "--dir", ".protean"],
    )
    with pytest.raises(SystemExit) as exc_info:
        check_compat_hook()
    return exc_info.value.code


def _live_ir_for_test7() -> dict:
    from protean.ir.builder import IRBuilder
    from protean.utils.domain_discovery import derive_domain

    domain = derive_domain(_TEST7_DOMAIN)
    try:
        domain.init()
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestCompatConfigDefaults:
    def test_defaults(self):
        config = CompatConfig()
        assert config.strictness == "strict"
        assert config.exclude == ()
        assert config.staleness_enabled is True

    def test_frozen(self):
        config = CompatConfig()
        with pytest.raises(Exception):
            config.strictness = "warn"  # type: ignore[misc]


@pytest.mark.no_test_domain
class TestCompatConfigValidation:
    @pytest.mark.parametrize(
        "field, value",
        [
            ("strictness", "strict"),
            ("strictness", "warn"),
            ("strictness", "off"),
            ("exclude", ("myapp.internal.LegacyEvent",)),
        ],
    )
    def test_accepts_a_valid_value(self, field, value):
        config = CompatConfig(**{field: value})
        assert getattr(config, field) == value

    @pytest.mark.parametrize("value", ["invalid", [], {}, 1])
    def test_invalid_strictness_raises_value_error(self, value):
        with pytest.raises(ValueError, match="Invalid strictness value"):
            CompatConfig(strictness=value)

    def test_non_mapping_domains_raises(self):
        with pytest.raises(ValueError, match="domains must be a mapping"):
            CompatConfig(domains=["identity"])  # type: ignore[arg-type]


@pytest.mark.no_test_domain
class TestIsExcluded:
    @pytest.mark.parametrize(
        "exclude, fqn, expected",
        [
            (("myapp.internal.LegacyEvent",), "myapp.internal.LegacyEvent", True),
            (("myapp.internal.LegacyEvent",), "myapp.models.User", False),
            ((), "anything.Foo", False),
            (("a.B", "c.D"), "a.B", True),
            (("a.B", "c.D"), "c.D", True),
            (("a.B", "c.D"), "e.F", False),
        ],
    )
    def test_matches_only_listed_fqns(self, exclude, fqn, expected):
        assert CompatConfig(exclude=exclude).is_excluded(fqn) is expected


@pytest.mark.no_test_domain
class TestLoadConfigDefaults:
    @pytest.mark.parametrize(
        "make_path",
        [lambda t: t, lambda t: t / "nonexistent", lambda t: str(t)],
        ids=["no file", "directory missing", "str path"],
    )
    def test_returns_defaults(self, tmp_path, make_path):
        assert load_config(make_path(tmp_path)) == CompatConfig()


@pytest.mark.no_test_domain
class TestLoadConfigFromFile:
    @pytest.mark.parametrize(
        "content, field, expected",
        [
            (
                '[compatibility]\nexclude = ["myapp.Legacy", "myapp.Old"]\n',
                "exclude",
                ("myapp.Legacy", "myapp.Old"),
            ),
            ("[staleness]\nenabled = false\n", "staleness_enabled", False),
        ],
        ids=["exclude", "staleness"],
    )
    def test_reads_a_setting(self, tmp_path, content, field, expected):
        _write_config(tmp_path, content)
        assert getattr(load_config(tmp_path), field) == expected

    def test_reads_full_config(self, tmp_path):
        _write_config(
            tmp_path,
            """\
[compatibility]
strictness = "off"
exclude = ["myapp.internal.LegacyEvent"]

[staleness]
enabled = false
""",
        )
        config = load_config(tmp_path)
        assert config.strictness == "off"
        assert config.exclude == ("myapp.internal.LegacyEvent",)
        assert config.staleness_enabled is False

    def test_empty_config_file_returns_defaults(self, tmp_path):
        _write_config(tmp_path, "")
        config = load_config(tmp_path)
        assert config == CompatConfig()

    def test_partial_config_merges_with_defaults(self, tmp_path):
        _write_config(tmp_path, '[compatibility]\nstrictness = "warn"\n')
        config = load_config(tmp_path)
        assert config.strictness == "warn"
        assert config.exclude == ()
        assert config.staleness_enabled is True


@pytest.mark.no_test_domain
class TestDeprecatedMinVersionsKey:
    """``min_versions_before_removal`` never had an effect (#2949)."""

    @pytest.mark.parametrize("value", ["3", "0", '"x"'])
    def test_a_file_with_the_key_loads_and_warns(self, tmp_path, value):
        _write_config(
            tmp_path,
            '[compatibility]\nstrictness = "warn"\n\n'
            f"[compatibility.deprecation]\nmin_versions_before_removal = {value}\n",
        )

        with pytest.warns(
            RemovedInProtean021Warning,
            match=r"min_versions_before_removal.*has no effect.*v0\.21\.0",
        ) as caught:
            config = load_config(tmp_path)

        assert config == CompatConfig(strictness="warn")
        assert [warning.filename for warning in caught] == [__file__]

    def test_a_file_without_the_key_loads_with_no_warning(self, tmp_path):
        _write_config(tmp_path, '[compatibility]\nstrictness = "warn"\n')

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert load_config(tmp_path).strictness == "warn"

    @pytest.mark.parametrize(
        "command",
        [
            ["diff", "--left", "ir.json", "--right", "ir.json"],
            ["check", "--domain", _TEST7_DOMAIN],
        ],
        ids=["ir diff", "ir check"],
    )
    def test_the_command_prints_the_warning_to_stderr(self, tmp_path, command):
        """Pytest installs its own warning filters, so this runs a fresh interpreter."""
        _write_config(
            tmp_path,
            "[compatibility.deprecation]\nmin_versions_before_removal = 3\n",
        )
        ir_file = tmp_path / "ir.json"
        ir_file.write_text(json.dumps({"clusters": {}}), encoding="utf-8")
        args = [str(ir_file) if arg == "ir.json" else arg for arg in command]

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from protean.cli import app; app()",
                "ir",
                *args,
                "--dir",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        assert "Traceback" not in result.stderr
        assert result.stderr.count("RemovedInProtean021Warning") == 1
        assert "RemovedInProtean021Warning" not in result.stdout

    def test_compat_config_does_not_hold_the_setting(self):
        assert "min_versions_before_removal" not in {
            f.name for f in dataclasses.fields(CompatConfig)
        }


@pytest.mark.no_test_domain
class TestLoadConfigErrors:
    @pytest.mark.parametrize(
        "content, message",
        [
            ("{ not valid toml }", "Invalid TOML"),
            ('[compatibility]\nstrictness = "invalid"\n', "Invalid strictness value"),
            ('[compatibility]\nexclude = "not a list"\n', "must be a list of strings"),
            ("[compatibility]\nexclude = [1, 2, 3]\n", "must be a list of strings"),
            ('[staleness]\nenabled = "yes"\n', "must be a boolean"),
            ('domains = ["identity"]\n', "domains must be a TOML table"),
            ("[domains]\nidentity = 3\n", "domains entries must be string"),
        ],
        ids=[
            "invalid toml",
            "invalid strictness",
            "non-list exclude",
            "non-string exclude items",
            "non-bool staleness",
            "non-table domains",
            "non-string domains entry",
        ],
    )
    def test_raises_on_an_invalid_value(self, tmp_path, content, message):
        _write_config(tmp_path, content)
        with pytest.raises(ValueError, match=message):
            load_config(tmp_path)

    def test_raises_on_unreadable_file(self, tmp_path):
        """A directory at config.toml makes the file unreadable."""
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "config.toml").mkdir()
        with pytest.raises(ValueError, match="Could not read"):
            load_config(tmp_path)


@pytest.mark.no_test_domain
class TestParseConfig:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ({}, CompatConfig()),
            ({"unknown_section": {"key": "value"}}, CompatConfig()),
            (
                {"compatibility": {"strictness": "warn"}},
                CompatConfig(strictness="warn"),
            ),
            ({"staleness": {"enabled": False}}, CompatConfig(staleness_enabled=False)),
        ],
        ids=[
            "empty",
            "unknown keys ignored",
            "compatibility without deprecation",
            "staleness without compatibility",
        ],
    )
    def test_fills_missing_settings_with_defaults(self, raw, expected):
        assert _parse_config(raw) == expected


@pytest.mark.no_test_domain
class TestStalenessWithConfig:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_returns_fresh_when_staleness_disabled(self):
        from protean.ir.staleness import StalenessStatus, check_staleness

        config = CompatConfig(staleness_enabled=False)
        result = check_staleness("publishing7.py", self._protean_dir, config=config)
        assert result.status == StalenessStatus.FRESH
        assert result.domain_checksum is None
        assert result.stored_checksum is None

    def test_staleness_enabled_by_default(self):
        from protean.ir.staleness import StalenessStatus, check_staleness

        # With no config file and no ir.json, an enabled check returns NO_IR.
        result = check_staleness("publishing7.py", self._protean_dir)
        assert result.status == StalenessStatus.NO_IR

    def test_config_loaded_from_file_when_not_provided(self):
        from protean.ir.staleness import StalenessStatus, check_staleness

        _write_config(self._protean_dir, "[staleness]\nenabled = false\n")
        result = check_staleness("publishing7.py", self._protean_dir)
        assert result.status == StalenessStatus.FRESH


@pytest.mark.no_test_domain
class TestDiffCLIWithConfig:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_diff_exits_0_when_strictness_off(self):
        # The baseline lacks a field the live domain has: a change exists, and
        # strictness=off must still exit 0 and print no diff.
        baseline_ir = json.loads(json.dumps(_live_ir_for_test7()))
        baseline_ir["checksum"] = "sha256:modified_baseline_off"
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "unique": False,
                "identifier": False,
            }
            break
        _write_config(self._protean_dir, '[compatibility]\nstrictness = "off"\n')
        _write_ir(self._protean_dir, baseline_ir)

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--domain",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == (
            "Compatibility checking is disabled (strictness=off)."
        )

    def test_diff_warn_mode_warns_and_exits_0_on_breaking(self):
        live_ir = _live_ir_for_test7()

        # The live domain lacks this baseline field, so the diff reports a breaking
        # removal.
        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline"
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "unique": False,
                "identifier": False,
            }
            break

        _write_config(self._protean_dir, '[compatibility]\nstrictness = "warn"\n')
        _write_ir(self._protean_dir, baseline_ir)

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--domain",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 0
        assert (
            "Warning: Breaking changes detected (strictness=warn, not blocking)."
            in " ".join(result.output.split())
        )


@pytest.mark.no_test_domain
class TestCheckCLIWithConfig:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_check_exits_0_when_staleness_disabled(self):
        _write_config(self._protean_dir, "[staleness]\nenabled = false\n")

        result = runner.invoke(
            app,
            [
                "ir",
                "check",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 0


@pytest.mark.no_test_domain
class TestCompatHookWithConfig:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_0_when_strictness_off(self, monkeypatch):
        from protean.cli.hooks import check_compat_hook

        _write_config(self._protean_dir, '[compatibility]\nstrictness = "off"\n')

        monkeypatch.setattr(
            sys,
            "argv",
            [
                "protean-check-compat",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        with pytest.raises(SystemExit) as exc_info:
            check_compat_hook()
        assert exc_info.value.code == 0


@pytest.mark.no_test_domain
class TestModuleExports:
    def test_compat_config_importable(self):
        from protean.ir import CompatConfig as C

        assert C is CompatConfig

    def test_load_config_importable(self):
        from protean.ir import load_config as lc

        assert lc is load_config

    def test_compat_config_in_all(self):
        import protean.ir

        assert "CompatConfig" in protean.ir.__all__

    def test_load_config_in_all(self):
        import protean.ir

        assert "load_config" in protean.ir.__all__


@pytest.mark.no_test_domain
class TestCompatConfigPostInitValidation:
    def test_rejects_non_bool_staleness_direct(self):
        with pytest.raises(ValueError, match="boolean"):
            CompatConfig(staleness_enabled="yes")  # type: ignore[arg-type]


@pytest.mark.no_test_domain
class TestParseConfigSectionTypeChecks:
    def test_compatibility_not_a_table(self):
        with pytest.raises(ValueError, match="compatibility must be a TOML table"):
            _parse_config({"compatibility": "strict"})

    def test_staleness_not_a_table(self):
        with pytest.raises(ValueError, match="staleness must be a TOML table"):
            _parse_config({"staleness": True})

    def test_deprecation_not_a_table(self):
        with pytest.raises(
            ValueError, match="compatibility.deprecation must be a TOML table"
        ):
            _parse_config({"compatibility": {"deprecation": "fast"}})

    def test_domains_not_a_table(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_config({"domains": ["identity"]})
        assert str(exc_info.value) == "domains must be a TOML table, not list"

    def test_domains_entry_not_a_string(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_config({"domains": {"identity": 3}})
        assert str(exc_info.value) == (
            'domains entries must be string key-value pairs (name = "module.path")'
        )

    def test_domains_table_maps_names_to_module_paths(self):
        config = _parse_config({"domains": {"identity": "identity.domain"}})
        assert config.domains == {"identity": "identity.domain"}


@pytest.mark.no_test_domain
class TestCheckCLIConfigError:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_check_exits_2_on_invalid_config(self):
        _write_config(self._protean_dir, "{ invalid toml }")
        result = runner.invoke(
            app,
            [
                "ir",
                "check",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 2


@pytest.mark.no_test_domain
class TestStalenessHookConfigError:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_invalid_config(self, capsys, monkeypatch):
        from protean.cli.hooks import check_staleness_hook

        _write_config(self._protean_dir, "{ invalid toml }")

        monkeypatch.setattr(
            sys,
            "argv",
            [
                "protean-check-staleness",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        with pytest.raises(SystemExit) as exc_info:
            check_staleness_hook()
        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "config.toml" in captured.err.lower()


@pytest.mark.no_test_domain
class TestCompatHookConfigError:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_invalid_config(self, capsys, monkeypatch):
        from protean.cli.hooks import check_compat_hook

        _write_config(self._protean_dir, "{ invalid toml }")

        monkeypatch.setattr(
            sys,
            "argv",
            [
                "protean-check-compat",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        with pytest.raises(SystemExit) as exc_info:
            check_compat_hook()
        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "config.toml" in captured.err.lower()


# A contract-level break reaches the hook through the diff's
# `summary.has_breaking_changes`, which the compatibility report does not hold.
@pytest.mark.no_test_domain
class TestCompatHookContractBreaking:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_1_on_contract_breaking_changes(self, capsys, monkeypatch):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        # The live domain lacks this published event, so the diff reports a
        # removal.
        baseline_ir["checksum"] = "sha256:hook_contract_breaking"
        baseline_events = baseline_ir.get("contracts", {}).get("events", [])
        baseline_events.append(
            {
                "fqn": "tests.fake.HookRemovedEvent",
                "type": "Tests.Fake.HookRemovedEvent.v1",
                "version": "v1",
                "fields": {"data": {"type": "String", "required": True}},
            }
        )
        baseline_ir.setdefault("contracts", {})["events"] = baseline_events

        code = _run_compat_hook(monkeypatch, self._protean_dir.parent, baseline_ir)
        assert code == 1
        err = capsys.readouterr().err
        assert "Breaking IR changes detected" in err
        assert "HookRemovedEvent" in err

    def test_exits_0_on_contract_breaking_warn_mode(self, monkeypatch):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:hook_contract_warn"
        baseline_events = baseline_ir.get("contracts", {}).get("events", [])
        baseline_events.append(
            {
                "fqn": "tests.fake.HookRemovedEventWarn",
                "type": "Tests.Fake.HookRemovedEventWarn.v1",
                "version": "v1",
                "fields": {"data": {"type": "String", "required": True}},
            }
        )
        baseline_ir.setdefault("contracts", {})["events"] = baseline_events

        _write_config(self._protean_dir, '[compatibility]\nstrictness = "warn"\n')

        code = _run_compat_hook(monkeypatch, self._protean_dir.parent, baseline_ir)
        assert code == 0


@pytest.mark.no_test_domain
class TestCompatHookWarnMode:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_exits_0_with_breaking_changes_in_warn_mode(self, capsys, monkeypatch):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline"
        for cluster in baseline_ir.get("clusters", {}).values():
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "unique": False,
                "identifier": False,
            }
            break

        _write_config(self._protean_dir, '[compatibility]\nstrictness = "warn"\n')

        code = _run_compat_hook(monkeypatch, self._protean_dir.parent, baseline_ir)
        assert code == 0

        captured = capsys.readouterr()
        assert "breaking" in captured.err.lower()
        assert "warn" in captured.err.lower()


@pytest.mark.no_test_domain
class TestCompatHookExclude:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_excluded_elements_not_counted_as_breaking(self, monkeypatch):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline"
        target_fqn = None
        for cluster_fqn, cluster in baseline_ir.get("clusters", {}).items():
            target_fqn = cluster_fqn
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "unique": False,
                "identifier": False,
            }
            break

        _write_config(
            self._protean_dir,
            f'[compatibility]\nexclude = ["{target_fqn}"]\n',
        )

        code = _run_compat_hook(monkeypatch, self._protean_dir.parent, baseline_ir)
        assert code == 0


@pytest.mark.no_test_domain
class TestDiffCLIExcludeFilter:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_excluded_breaking_change_exits_3_not_1(self):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline"
        target_fqn = None
        for cluster_fqn, cluster in baseline_ir.get("clusters", {}).items():
            target_fqn = cluster_fqn
            cluster["aggregate"]["fields"]["extra_required_field"] = {
                "type": "String",
                "required": True,
                "unique": False,
                "identifier": False,
            }
            break

        _write_config(
            self._protean_dir,
            f'[compatibility]\nexclude = ["{target_fqn}"]\n',
        )
        _write_ir(self._protean_dir, baseline_ir)

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--domain",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        # The exclude filter drops the breaking change, so the remaining changes
        # are not breaking and the exit code is 3.
        assert result.exit_code == 3


@pytest.mark.no_test_domain
class TestDiffCLIContractBreaking:
    @pytest.fixture(autouse=True)
    def reset_path(self, tmp_path):
        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_contract_breaking_exits_1(self):
        # A removed published event sets `summary.has_breaking_changes`, which
        # `ir diff` checks apart from `report.is_breaking`.
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline_contracts"
        baseline_events = baseline_ir.get("contracts", {}).get("events", [])
        baseline_events.append(
            {
                "fqn": "tests.fake.RemovedEvent",
                "type": "Tests.Fake.RemovedEvent.v1",
                "version": "v1",
                "fields": {"data": {"type": "String", "required": True}},
            }
        )
        baseline_ir.setdefault("contracts", {})["events"] = baseline_events

        _write_ir(self._protean_dir, baseline_ir)

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--domain",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 1

    def test_contract_breaking_warn_exits_0(self):
        live_ir = _live_ir_for_test7()

        baseline_ir = json.loads(json.dumps(live_ir))
        baseline_ir["checksum"] = "sha256:modified_baseline_contracts_warn"
        baseline_events = baseline_ir.get("contracts", {}).get("events", [])
        baseline_events.append(
            {
                "fqn": "tests.fake.RemovedEvent2",
                "type": "Tests.Fake.RemovedEvent2.v1",
                "version": "v1",
                "fields": {"data": {"type": "String", "required": True}},
            }
        )
        baseline_ir.setdefault("contracts", {})["events"] = baseline_events

        _write_config(self._protean_dir, '[compatibility]\nstrictness = "warn"\n')
        _write_ir(self._protean_dir, baseline_ir)

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--domain",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 0

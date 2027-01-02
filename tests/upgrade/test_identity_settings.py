"""Where ``protean upgrade`` reads a domain's identity settings."""

import shutil
import sys
from pathlib import Path

import pytest

from protean.upgrade_rewrite.identity import IdentitySettings, identity_settings
from protean.upgrade_rewrite.scope import load_project
from tests.support.upgrade_roles import (
    INTEGER,
    ROLES,
    STRING,
    UUID,
    outcome,
    project,
    run,
    upgrade,
)

SECTION = "[tool.protean]\n"
DOMAIN = "from protean import Domain\n\nshop = Domain(config={config})\n"


def _add(folder: Path, *modules: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for module in modules:
        shutil.copy(ROLES / module, folder / module)
    return folder / modules[0]


def _settings_of_dict(folder: Path, config: str) -> IdentitySettings | None:
    """Return the settings read for a domain whose ``config=`` is that source text."""
    path = _add(folder, "order.py")
    (folder / "domain.py").write_text(DOMAIN.format(config=config))
    return identity_settings(load_project(folder), path)


def _annotation(result) -> str:
    """Return the type that the rewrite wrote on ``Order.order_id``."""
    line = result.line("Order.order_id")
    assert line.endswith(" = auto(identifier=True)"), line
    return line.removeprefix("order_id: ").removesuffix(" = auto(identifier=True)")


def _assert_unreadable(result) -> None:
    """Assert that each site that depends on the settings is left with their names."""
    for name in ("Order.order_id", "Order.ref", "Order.customer_id"):
        assert result.left(name), name
        assert "cannot read this domain's `identity_strategy`" in result.fix(name)
        assert "`uuid.UUID`" in result.fix(name)
    assert result.line("Order.placed_at").endswith('timestamp(on="create")')
    assert result.line("Product.sku") == (
        "sku: str = field(identifier=True, max_length=20)"
    )


class TestConfigFile:
    def test_pyproject_section(self, tmp_path):
        root = project(tmp_path, "order.py")
        (root / "pyproject.toml").write_text(SECTION + INTEGER)
        result = outcome(root / "order.py")
        assert result.line("Order.order_id") == "order_id: int = auto(identifier=True)"
        assert result.codes("Order.order_id") == {"FIELD_HOLDS_INT"}
        files = [getattr(module, "__file__", None) for module in sys.modules.values()]
        assert not [file for file in files if file and Path(file).is_relative_to(root)]

    def test_no_config_file_takes_the_defaults(self, tmp_path):
        path = _add(tmp_path / "a" / "b" / "c", "order.py")
        assert _annotation(outcome(path)) == "str"

    def test_dotted_file_wins_over_pyproject(self, tmp_path):
        root = project(tmp_path, "order.py")
        (root / ".domain.toml").write_text(UUID)
        (root / "pyproject.toml").write_text(SECTION + INTEGER)
        assert _annotation(outcome(root / "order.py")) == "uuid.UUID"

    def test_file_two_parents_up(self, tmp_path):
        path = _add(tmp_path / "a" / "b", "order.py")
        (tmp_path / "domain.toml").write_text(INTEGER)
        assert _annotation(outcome(path)) == "int"

    def test_generated_project_layout(self, tmp_path):
        package = tmp_path / "src" / "shop"
        path = _add(package, "order.py", "domain_plain.py")
        (package / "domain.toml").write_text(UUID)
        (tmp_path / "pyproject.toml").write_text('[project]\nname = "shop"\n')
        assert _annotation(outcome(path, tmp_path)) == "uuid.UUID"

    def test_module_below_the_domain_folder(self, tmp_path):
        package = tmp_path / "shop"
        _add(package, "domain_plain.py")
        (package / "domain.toml").write_text(UUID)
        path = _add(package / "a" / "b" / "c", "order.py")
        assert _annotation(outcome(path, tmp_path)) == "uuid.UUID"

    def test_two_folders_in_one_run(self, tmp_path):
        text = _add(tmp_path / "text", "order.py")
        (tmp_path / "text" / "domain.toml").write_text(STRING)
        uuids = _add(tmp_path / "uuids", "order.py")
        (tmp_path / "uuids" / "domain.toml").write_text(UUID)
        assert _annotation(outcome(text, tmp_path)) == "str"
        assert "order_id: uuid.UUID = auto(identifier=True)" in uuids.read_text()

    @pytest.mark.parametrize(
        "config",
        ["identity_type = \n", 'identity_type = "text"\n', "identity_type = 5\n"],
    )
    def test_file_the_pass_cannot_use(self, tmp_path, config):
        _assert_unreadable(run(tmp_path, "order.py", config=config))

    @pytest.mark.parametrize("config", ["tool = 5\n", "[tool]\nprotean = 5\n"])
    def test_pyproject_section_that_is_no_table(self, tmp_path, config):
        root = project(tmp_path, "order.py", "domain_plain.py")
        (root / "pyproject.toml").write_text(config)
        _assert_unreadable(outcome(root / "order.py", root))

    def test_unknown_strategy(self, tmp_path):
        config = 'identity_strategy = "random"\n'
        _assert_unreadable(run(tmp_path, "order.py", config=config))

    def test_one_read_for_each_run(self, tmp_path):
        path = tmp_path / "domain.toml"
        path.write_text(INTEGER)
        found = load_project(tmp_path)
        assert found.config(path) == {"identity_type": "integer"}
        path.write_text(UUID)
        assert found.config(path) == {"identity_type": "integer"}
        assert load_project(tmp_path).config(path) == {"identity_type": "uuid"}

    def test_settings_come_from_the_first_read(self, tmp_path):
        path = tmp_path / "domain.toml"
        path.write_text(INTEGER)
        found = load_project(tmp_path)
        first = identity_settings(found, tmp_path / "order.py")
        path.write_text(UUID)
        second = identity_settings(found, tmp_path / "invoice.py")
        assert first == second == IdentitySettings("uuid", "integer")


class TestDomainCall:
    @pytest.mark.parametrize(
        "module, annotation",
        [
            ("domain_literal.py", "int"),
            ("domain_positional.py", "int"),
            ("domain_other_key.py", "str"),
            ("domain_section.py", "str"),
            ("domain_none.py", "uuid.UUID"),
            ("domain_plain.py", "uuid.UUID"),
        ],
    )
    def test_dict_wins_over_the_file(self, tmp_path, module, annotation):
        root = project(tmp_path, "order.py", module, config=UUID)
        assert _annotation(outcome(root / "order.py", root)) == annotation

    @pytest.mark.parametrize(
        "module",
        [
            "domain_named.py",
            "domain_computed.py",
            "domain_unpacked.py",
            "domain_unknown.py",
            "domain_arguments.py",
        ],
    )
    def test_unsettled_config_leaves_the_sites(self, tmp_path, module):
        root = project(tmp_path, "order.py", module, config=UUID)
        _assert_unreadable(outcome(root / "order.py", root))

    def test_unsettled_root_path_takes_the_file(self, tmp_path):
        """A domain with an unsettled ``root_path`` owns no folder."""
        root = project(tmp_path, "order.py", "domain_root_path.py", config=UUID)
        assert _annotation(outcome(root / "order.py", root)) == "uuid.UUID"

    @pytest.mark.parametrize("module", ["domain_options.py", "domain_all_arguments.py"])
    def test_unpacked_arguments_may_hold_the_config(self, tmp_path, module):
        root = project(tmp_path, "order.py", module, config=UUID)
        _assert_unreadable(outcome(root / "order.py", root))

    @pytest.mark.parametrize(
        "module", ["domain_none_options.py", "domain_positional_options.py"]
    )
    def test_stated_config_beside_options(self, tmp_path, module):
        """``**options`` cannot hold a second ``config``."""
        root = project(tmp_path, "order.py", module, config=INTEGER)
        assert _annotation(outcome(root / "order.py", root)) == "int"

    def test_strategy_from_the_dict(self, tmp_path):
        root = project(tmp_path, "order.py", "domain_strategy.py", config=UUID)
        result = outcome(root / "order.py", root)
        assert _annotation(result) == "int"
        assert "`function` strategy" in result.fix(
            "Order.ref", "FIELD_GENERATOR_CHANGED"
        )

    def test_dict_of_a_domain_that_owns_no_folder(self, tmp_path):
        root = project(tmp_path, "order.py", "domain_options_literal.py", config=UUID)
        _assert_unreadable(outcome(root / "order.py", root))

    def test_equal_dict_of_a_domain_that_owns_no_folder(self, tmp_path):
        root = project(
            tmp_path, "order.py", "domain_options_literal.py", config=INTEGER
        )
        assert _annotation(outcome(root / "order.py", root)) == "int"

    def test_domain_that_owns_no_folder_in_another_folder(self, tmp_path):
        path = _add(tmp_path / "orders", "order.py")
        _add(tmp_path / "other", "domain_options_literal.py")
        (tmp_path / "domain.toml").write_text(UUID)
        assert _annotation(outcome(path, tmp_path)) == "uuid.UUID"

    def test_domains_that_disagree(self, tmp_path):
        root = project(tmp_path, "order.py", "domain_literal.py", "domain_other_key.py")
        _assert_unreadable(outcome(root / "order.py", root))

    def test_domains_that_agree(self, tmp_path):
        root = project(
            tmp_path, "order.py", "domain_literal.py", "domain_positional.py"
        )
        assert _annotation(outcome(root / "order.py", root)) == "int"


class TestConfigWrites:
    """A statement below ``Domain(...)`` that changes the config."""

    def _project(self, tmp_path: Path, statement: str) -> Path:
        root = project(tmp_path, "order.py", "domain_plain.py", config=INTEGER)
        path = root / "domain_plain.py"
        path.write_text(f"{path.read_text()}\n{statement}\n")
        return root

    @pytest.mark.parametrize(
        "statement",
        [
            'domain.config["identity_type"] = "string"',
            'domain.config["identity_type"] = IdentityType.STRING.value',
            'domain.config["identity_strategy"] = "function"',
            'domain.config.update({"identity_type": "string"})',
            'domain.config.update(identity_type="string")',
            "domain.config.update(settings)",
            "domain.config[key] = value",
            'domain.config = {"identity_type": "string"}',
            "domain.config = {}",
            'domain.config.update({"identity_type": "integer", "identity_type": "a"})',
            'domain.config["identity_type"], other = "string", 1',
            '[other, *domain.config["identity_type"]] = values',
            'domain.config["identity_type"], other = values',
        ],
    )
    def test_a_changed_setting_leaves_the_sites(self, tmp_path, statement):
        root = self._project(tmp_path, statement)
        _assert_unreadable(outcome(root / "order.py", root))

    @pytest.mark.parametrize(
        "statement",
        [
            'domain.config["command_processing"] = "sync"',
            'domain.config["databases"]["default"] = {"provider": "sqlite"}',
            'domain.config.update({"event_processing": "sync"})',
            'domain.config["identity_type"] = "integer"',
            'domain.config.update({"identity_type": "a", "identity_type": "integer"})',
            'domain.config["identity_type"], other = "integer", 1',
        ],
    )
    def test_any_other_write_keeps_the_settings(self, tmp_path, statement):
        root = self._project(tmp_path, statement)
        assert _annotation(outcome(root / "order.py", root)) == "int"

    @pytest.mark.parametrize(
        "helper",
        [
            pytest.param(
                "def configure(target):\n"
                '    target.config["identity_type"] = "string"\n\n\n'
                "configure(domain)",
                id="the-domain",
            ),
            pytest.param(
                "def configure(config):\n"
                '    config["identity_type"] = "string"\n\n\n'
                "configure(config=domain.config)",
                id="the-config",
            ),
            pytest.param(
                "def write(target):\n"
                '    target.config["identity_type"] = "string"\n\n\n'
                "def configure(target):\n    write(target)\n    configure(target)\n\n\n"
                "configure(domain)",
                id="a-helper-that-calls-a-helper",
            ),
        ],
    )
    def test_a_helper_that_changes_its_argument(self, tmp_path, helper):
        root = self._project(tmp_path, helper)
        _assert_unreadable(outcome(root / "order.py", root))

    @pytest.mark.parametrize(
        "helper",
        [
            pytest.param(
                'def configure(target):\n    target.config["identity_type"] = "string"',
                id="no-call",
            ),
            pytest.param(
                "def configure(target, other=None):\n"
                '    target.config["identity_type"] = "string"\n\n\n'
                "configure(None, other=domain)",
                id="another-argument",
            ),
        ],
    )
    def test_a_helper_that_never_gets_the_domain(self, tmp_path, helper):
        root = self._project(tmp_path, helper)
        assert _annotation(outcome(root / "order.py", root)) == "int"

    @pytest.mark.parametrize("key", ["identity_type", "event_processing"])
    def test_a_helper_module_without_the_word_config(self, tmp_path, key):
        root = project(
            tmp_path,
            "order.py",
            "domain_plain.py",
            "settings_helper.py",
            "settings_helper_call.py",
            config=INTEGER,
        )
        (root / "__init__.py").touch()
        helper = root / "settings_helper.py"
        helper.write_text(helper.read_text().replace("identity_type", key))
        assert "config" not in helper.read_text()
        result = outcome(root / "order.py", root)
        if key == "identity_type":
            _assert_unreadable(result)
        else:
            assert _annotation(result) == "int"

    def test_a_relative_import_in_a_function(self, tmp_path):
        root = project(
            tmp_path,
            "order.py",
            "domain_plain.py",
            "relative_config_write.py",
            config=INTEGER,
        )
        (root / "__init__.py").touch()
        _assert_unreadable(outcome(root / "order.py", root))

    def test_a_write_to_another_domain(self, tmp_path):
        root = project(tmp_path, "order.py", "domain_plain.py", config=INTEGER)
        other = _add(root / "billing", "domain_plain.py")
        other.write_text(
            f'{other.read_text()}\ndomain.config["identity_type"] = "string"\n'
        )
        assert _annotation(outcome(root / "order.py", root)) == "int"

    def test_a_domain_that_owns_no_folder(self, tmp_path):
        root = project(
            tmp_path, "order.py", "domain_options_literal.py", config=INTEGER
        )
        path = root / "domain_options_literal.py"
        path.write_text(
            f'{path.read_text()}\ndomain.config["identity_type"] = "string"\n'
        )
        _assert_unreadable(outcome(root / "order.py", root))


class TestEnvironment:
    def test_unset_variable_in_another_key(self, tmp_path, monkeypatch):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        config = (
            INTEGER + '[databases.default]\nprovider = "postgresql"\n'
            'database_uri = "${DATABASE_URL}"\n'
        )
        result = run(tmp_path, "order.py", config=config)
        assert _annotation(result) == "int"
        assert result.exit_code == 0

    def test_unset_variable_in_an_identity_value(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SHOP_IDENTITY_TYPE", raising=False)
        root = project(
            tmp_path,
            *("order.py", "date_role.py"),
            config='identity_type = "${SHOP_IDENTITY_TYPE}"\n',
        )
        before = {path: path.read_bytes() for path in root.iterdir()}
        result = upgrade(root)
        assert result.exit_code != 0
        assert "SHOP_IDENTITY_TYPE" in result.output + str(result.exception)
        assert {path: path.read_bytes() for path in root.iterdir()} == before

    def test_unset_variable_in_the_strategy(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SHOP_STRATEGY", raising=False)
        config = 'identity_strategy = "${SHOP_STRATEGY}"\n'
        root = project(tmp_path, "order.py", config=config)
        before = (root / "order.py").read_bytes()
        result = upgrade(root)
        assert result.exit_code != 0
        assert "SHOP_STRATEGY" in result.output + str(result.exception)
        assert (root / "order.py").read_bytes() == before

    def test_section_that_is_no_table(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "staging")
        _assert_unreadable(run(tmp_path, "order.py", config="staging = 5\n"))

    def test_setting_named_like_the_environment(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        config = "testing = true\n" + INTEGER
        assert _annotation(run(tmp_path, "order.py", config=config)) == "int"

    @pytest.mark.parametrize(
        ("environment", "value", "expected"),
        [
            ("testing", "True", IdentitySettings("uuid", "integer")),
            ("testing", "FLAG", None),
            ("testing", "load()", None),
            ("lint", "True", None),
        ],
    )
    def test_setting_of_the_dict_named_like_the_environment(
        self, tmp_path, monkeypatch, environment, value, expected
    ):
        monkeypatch.setenv("PROTEAN_ENV", environment)
        config = f'{{"{environment}": {value}, "identity_type": "integer"}}'
        assert _settings_of_dict(tmp_path, config) == expected

    @pytest.mark.parametrize(
        ("config", "identity_type"),
        [
            (
                '{"testing": {"identity_type": "integer"}, "identity_type": "string"}',
                "integer",
            ),
            ('{"testing": {"identity_type": "integer"}, "testing": True}', "string"),
            ('{"testing": True, "testing": {"identity_type": "integer"}}', "integer"),
        ],
    )
    def test_table_of_the_dict_under_a_setting_named_like_the_environment(
        self, tmp_path, monkeypatch, config, identity_type
    ):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        expected = IdentitySettings("uuid", identity_type)
        assert _settings_of_dict(tmp_path, config) == expected

    @pytest.mark.parametrize(
        "value, annotation", [(None, "int"), ("uuid", "uuid.UUID")]
    )
    def test_variable_with_a_default(self, tmp_path, monkeypatch, value, annotation):
        monkeypatch.delenv("SHOP_IDENTITY_TYPE", raising=False)
        if value:
            monkeypatch.setenv("SHOP_IDENTITY_TYPE", value)
        config = 'identity_type = "${SHOP_IDENTITY_TYPE|integer}"\n'
        assert _annotation(run(tmp_path, "order.py", config=config)) == annotation

    @pytest.mark.parametrize(
        "environment, annotation", [("staging", "int"), ("production", "str")]
    )
    def test_section_of_the_file(self, tmp_path, monkeypatch, environment, annotation):
        monkeypatch.setenv("PROTEAN_ENV", environment)
        config = STRING + "[staging]\n" + INTEGER
        assert _annotation(run(tmp_path, "order.py", config=config)) == annotation

    @pytest.mark.parametrize(
        "environment, annotation", [("staging", "int"), ("production", "str")]
    )
    def test_section_of_the_dict(self, tmp_path, monkeypatch, environment, annotation):
        monkeypatch.setenv("PROTEAN_ENV", environment)
        root = project(tmp_path, "order.py", "domain_section.py")
        assert _annotation(outcome(root / "order.py", root)) == annotation

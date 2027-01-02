"""The database adapter that ``protean upgrade`` reads from a project's config."""

from pathlib import Path

import pytest

from protean.upgrade_rewrite.providers import Adapter, adapter
from protean.upgrade_rewrite.scope import load_project

SQLITE = '[databases.default]\nprovider = "sqlite"\n'
DOMAIN = "from protean import Domain\n\nshop = Domain({arguments})\n"
VARIABLE = "SHOP_TEST_PROVIDER"


@pytest.fixture(autouse=True)
def no_environment(monkeypatch):
    monkeypatch.delenv("PROTEAN_ENV", raising=False)
    monkeypatch.delenv(VARIABLE, raising=False)


def _of_config(tmp_path: Path, config: str, database: str = "default") -> Adapter:
    (tmp_path / "domain.toml").write_text(config)
    return adapter(load_project(tmp_path), tmp_path / "order.py", database)


def _of_call(tmp_path: Path, arguments: str, config: str = "") -> Adapter:
    """Return the adapter for a module in the folder of ``Domain(<arguments>)``."""
    shop = tmp_path / "shop"
    shop.mkdir()
    (tmp_path / "pyproject.toml").touch()
    (shop / "domain.py").write_text(DOMAIN.format(arguments=arguments))
    (shop / "order.py").touch()
    if config:
        (shop / "domain.toml").write_text(config)
    return adapter(load_project(tmp_path), shop / "order.py", "default")


class TestConfigFile:
    def test_no_config_file_means_memory(self, tmp_path):
        found = adapter(load_project(tmp_path), tmp_path / "order.py", "default")
        assert found == Adapter("memory")

    def test_the_named_provider(self, tmp_path):
        assert _of_config(tmp_path, SQLITE) == Adapter("sqlite")

    def test_each_database_has_its_own_provider(self, tmp_path):
        config = f'{SQLITE}\n[databases.search]\nprovider = "elasticsearch"\n'
        assert _of_config(tmp_path, config, "search") == Adapter("elasticsearch")
        assert _of_config(tmp_path, config) == Adapter("sqlite")

    def test_pyproject(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text(
            '[tool.protean.databases.default]\nprovider = "mssql"\n'
        )
        found = adapter(load_project(tmp_path), tmp_path / "order.py", "default")
        assert found == Adapter("mssql")

    @pytest.mark.parametrize(
        "config",
        [SQLITE, "[databases.search]\ndatabase_uri = 'x'\n", "databases = 5\n"],
    )
    def test_a_database_with_no_provider(self, tmp_path, config):
        assert _of_config(tmp_path, config, "search") == Adapter(
            None, "the config names no provider the command can read for `search`"
        )

    @pytest.mark.parametrize("config", ["[databases", "[tool]\nprotean = 5\n"])
    def test_a_file_the_command_cannot_read(self, tmp_path, config):
        (tmp_path / "pyproject.toml").write_text(config)
        found = adapter(load_project(tmp_path), tmp_path / "order.py", "default")
        assert found == Adapter(None, "the command cannot read the config file")


class TestVariables:
    def test_a_variable_with_a_value(self, tmp_path, monkeypatch):
        monkeypatch.setenv(VARIABLE, "postgresql")
        config = SQLITE.replace("sqlite", f"${{{VARIABLE}}}")
        assert _of_config(tmp_path, config) == Adapter("postgresql")

    def test_a_variable_with_a_default(self, tmp_path):
        config = SQLITE.replace("sqlite", f"${{{VARIABLE}|mysql}}")
        assert _of_config(tmp_path, config) == Adapter("mysql")

    def test_a_variable_with_no_value(self, tmp_path):
        found = _of_config(tmp_path, SQLITE.replace("sqlite", f"${{{VARIABLE}}}"))
        assert found.name is None
        assert found.reason.startswith("the provider of `default` is unknown: ")
        assert VARIABLE in found.reason

    def test_an_unset_variable_in_another_key(self, tmp_path):
        config = f'{SQLITE}database_uri = "${{{VARIABLE}}}"\n'
        assert _of_config(tmp_path, config) == Adapter("sqlite")


class TestEnvironmentSections:
    OTHER = f'{SQLITE}\n[production.databases.default]\nprovider = "postgresql"\n'

    def test_a_section_with_another_provider(self, tmp_path):
        assert _of_config(tmp_path, self.OTHER) == Adapter(
            None,
            "the `production` section of the config names another provider for "
            "`default`",
        )

    def test_a_section_with_the_same_provider(self, tmp_path):
        config = self.OTHER.replace("postgresql", "sqlite")
        assert _of_config(tmp_path, config) == Adapter("sqlite")

    def test_a_section_that_changes_another_key(self, tmp_path):
        config = f'{SQLITE}\n[production.databases.default]\ndatabase_uri = "x"\n'
        assert _of_config(tmp_path, config) == Adapter("sqlite")

    def test_the_active_section_wins(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "production")
        assert _of_config(tmp_path, self.OTHER) == Adapter("postgresql")

    def test_an_active_section_that_is_no_table(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "production")
        assert _of_config(tmp_path, f"production = 5\n{SQLITE}") == Adapter(
            None, "the command cannot read the config file"
        )

    def test_a_setting_named_like_the_environment(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        assert _of_config(tmp_path, f"testing = true\n{SQLITE}") == Adapter("sqlite")

    def test_a_table_under_a_setting_named_like_the_environment(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        config = f'{SQLITE}\n[testing.databases.default]\nprovider = "postgresql"\n'
        assert _of_config(tmp_path, config) == Adapter("postgresql")

    def test_an_absent_setting_named_like_the_environment(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        assert _of_config(tmp_path, SQLITE) == Adapter("sqlite")

    def test_a_table_setting_named_like_the_environment(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "lint")
        assert _of_config(tmp_path, f"lint = true\n{SQLITE}") == Adapter(
            None, "the command cannot read the config file"
        )


class TestDomainCall:
    def test_a_dict_literal_replaces_the_config_file(self, tmp_path):
        arguments = 'config={"databases": {"default": {"provider": "mysql"}}}'
        assert _of_call(tmp_path, arguments, SQLITE) == Adapter("mysql")

    def test_a_value_the_source_does_not_state(self, tmp_path):
        arguments = 'config={"databases": {"default": {"provider": PROVIDER}}}'
        assert _of_call(tmp_path, arguments) == Adapter(
            None, "the config names no provider the command can read for `default`"
        )

    def test_a_positional_config_replaces_the_config_file(self, tmp_path):
        literal = '{"databases": {"default": {"provider": "mysql"}}}'
        arguments = f'None, "shop", {literal}'
        assert _of_call(tmp_path, arguments, SQLITE) == Adapter("mysql")

    @pytest.mark.parametrize("config", ["load()", "{NAME: {}}"])
    def test_a_config_that_is_no_literal(self, tmp_path, config):
        assert _of_call(tmp_path, f"config={config}", SQLITE) == Adapter(
            None, "the `config` of `shop` is not a dict literal"
        )

    @pytest.mark.parametrize("arguments", ["**options", "*arguments"])
    def test_a_call_that_unpacks_arguments(self, tmp_path, arguments):
        assert _of_call(tmp_path, arguments, SQLITE) == Adapter(
            None, "the `Domain(...)` call of `shop` unpacks arguments"
        )

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("True", Adapter("mysql")),
            ("FLAG", Adapter(None, "the `config` of `shop` is not a dict literal")),
            ("load()", Adapter(None, "the `config` of `shop` is not a dict literal")),
        ],
    )
    def test_a_setting_named_like_the_environment(
        self, tmp_path, monkeypatch, value, expected
    ):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        databases = '"databases": {"default": {"provider": "mysql"}}'
        arguments = f'config={{"testing": {value}, {databases}}}'
        assert _of_call(tmp_path, arguments) == expected

    def test_no_config_argument_reads_the_file(self, tmp_path):
        assert _of_call(tmp_path, "config=None", SQLITE) == Adapter("sqlite")

    def test_two_domains_of_one_folder_disagree(self, tmp_path):
        arguments = (
            'name="a")\nsecond = Domain('
            'config={"databases": {"default": {"provider": "mysql"}}}'
        )
        assert _of_call(tmp_path, arguments, SQLITE) == Adapter(
            None, "the project's domains configure `default` differently"
        )


class TestConfigWrites:
    """A statement after the ``Domain(...)`` call changes the provider."""

    @pytest.mark.parametrize(
        ("statement", "known"),
        [
            ('shop.config["databases"]["default"]["provider"] = "memory"', False),
            ('shop.config["databases"]["default"] = {"database_uri": "x"}', False),
            ('shop.config["databases"] = load()', False),
            ("shop.config = load()", False),
            ("shop.config[KEY] = load()", False),
            ("shop.config.update(load())", False),
            ("shop.config.update(databases=load())", False),
            ('shop.config["databases"].update(default=load())', False),
            ('shop.config.get("databases").pop("default")', False),
            ('shop.config["databases"].clear()', False),
            ('del shop.config["databases"]["default"]', False),
            ('shop.config["databases"] |= load()', False),
            ('settings = shop.config\nsettings["databases"] = load()', False),
            ('shop.config["databases"]: dict = load()', False),
            (
                (
                    "cfg = shop.config\ndatabases = cfg['databases']\n"
                    "databases['default']['provider'] = 'memory'"
                ),
                False,
            ),
            (
                (
                    "cfg: dict = shop.config\n"
                    "cfg['databases']['default']['provider'] = 'memory'"
                ),
                False,
            ),
            (
                "if (cfg := shop.config):\n    cfg['databases'] = load()",
                False,
            ),
            (
                (
                    "cfg = shop.config\ncfg = cfg['databases']\n"
                    "cfg['default']['provider'] = 'memory'"
                ),
                False,
            ),
            (
                (
                    "db = shop.config['databases']['search']\n"
                    "db = shop.config['databases']['default']\n"
                    "db['provider'] = 'memory'"
                ),
                False,
            ),
            ("databases = shop.config['databases']\ndatabases |= load()", False),
            ("a = b\nb = a\nb['databases'] = load()", True),
            ("node = shop.config\nnode = node['x']\nnode['y'] = 1", True),
            (
                (
                    "db = shop.config['databases']\nother = db['search']\n"
                    "other['provider'] = 'memory'"
                ),
                True,
            ),
            ('shop.config["databases"]["default"]["provider"] = "sqlite"', True),
            ('shop.config["databases"]["default"]["database_uri"] = "x"', True),
            ('shop.config["databases"]["search"] = load()', True),
            ('shop.config["event_processing"] = "sync"', True),
            ("shop.config.update({'identity_type': 'uuid'})", True),
            ('other.config["databases"] = load()', True),
        ],
    )
    def test_the_provider_after_the_statement(self, tmp_path, statement, known):
        arguments = 'config={"databases": {"default": {"provider": "sqlite"}}})\n'
        found = _of_call(tmp_path, f"{arguments}{statement}\nprint(")

        reason = (
            f"`domain.py:{4 + statement.count(chr(10))}` changes the config of `shop`"
        )
        assert found == (Adapter("sqlite") if known else Adapter(None, reason))

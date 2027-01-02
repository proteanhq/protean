import logging
import os
import sys
import warnings
from pathlib import Path

import pytest

from protean import Domain
from protean.domain.config import Config2, _find_config_file
from protean.exceptions import ConfigurationError
from protean.utils.domain_discovery import derive_domain
from tests.shared import change_working_directory_to

NO_CONFIG_MESSAGE = "No configuration file found"


def _no_config_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "protean.domain.config"
        and NO_CONFIG_MESSAGE in record.getMessage()
    ]


class TestLoadingTOML:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield

        sys.path[:] = original_path
        os.chdir(cwd)

    def test_loading_domain_config(self, test_domain):
        assert test_domain is not None
        assert test_domain.config["databases"]["default"]["provider"] == "memory"
        assert all(
            key in test_domain.config["databases"] for key in ["default", "memory"]
        )
        assert all(
            key in test_domain.config
            for key in ["databases", "caches", "brokers", "event_store"]
        )

    @pytest.mark.no_test_domain
    def test_domain_detects_config_file(self):
        change_working_directory_to("test14")

        domain = derive_domain("domain14")
        assert domain is not None
        assert domain.config["custom"]["FOO"] == "bar"

    @pytest.mark.no_test_domain
    def test_domain_prioritizes_dot_domain_toml_over_domain_toml(self):
        change_working_directory_to("test15")

        domain = derive_domain("domain15")
        assert domain is not None
        assert domain.config["custom"]["FOO"] == "baz"

    @pytest.mark.no_test_domain
    def test_domain_prioritizes_domain_toml_over_pyproject(self):
        change_working_directory_to("test16")

        domain = derive_domain("domain16")
        assert domain is not None
        assert domain.config["custom"]["FOO"] == "qux"

    @pytest.mark.no_test_domain
    def test_domain_picks_pyproject_toml_in_the_absence_of_other_config_files(self):
        change_working_directory_to("test17")

        domain = derive_domain("domain17")
        assert domain is not None
        assert domain.config["custom"]["FOO"] == "quux"

    @pytest.mark.no_test_domain
    def test_no_warning_if_config_file_not_found(self):
        change_working_directory_to("test19")

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            domain = derive_domain("domain19")

        assert _find_config_file(domain.root_path) is None
        assert domain.config["databases"]["default"]["provider"] == "memory"
        assert not [w for w in caught if NO_CONFIG_MESSAGE in str(w.message)]


@pytest.mark.no_test_domain
class TestDomainWithoutConfigFile:
    @pytest.fixture(autouse=True)
    def no_config_in_reach(self, tmp_path):
        # A config file in tmp_path or its 2 parents would make every test
        # here pass without exercising the no-config path.
        assert _find_config_file(str(tmp_path)) is None

    def test_construction_raises_no_warning(self, tmp_path):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            Domain(name="Test", root_path=str(tmp_path))

        assert not [w for w in caught if NO_CONFIG_MESSAGE in str(w.message)]

    def test_load_from_path_returns_defaults_without_warning(self, tmp_path):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            config = Config2.load_from_path(str(tmp_path))

        assert config["databases"]["default"]["provider"] == "memory"
        assert not [w for w in caught if NO_CONFIG_MESSAGE in str(w.message)]

    def test_construction_logs_nothing(self, tmp_path, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.domain.config")

        Domain(name="Test", root_path=str(tmp_path))

        assert _no_config_records(caplog) == []

    def test_init_logs_the_searched_directory_at_debug(self, tmp_path, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.domain.config")
        domain = Domain(name="Test", root_path=str(tmp_path))

        domain.init(traverse=False)

        records = _no_config_records(caplog)
        assert len(records) == 1
        assert records[0].levelno == logging.DEBUG
        assert records[0].getMessage() == (
            f"No configuration file found in {domain.root_path} or its "
            "immediate 2 parent directories. Using default configuration."
        )

    def test_second_init_does_not_log_again(self, tmp_path, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.domain.config")
        domain = Domain(name="Test", root_path=str(tmp_path))
        domain.init(traverse=False)
        assert len(_no_config_records(caplog)) == 1

        domain.init(traverse=False)

        assert len(_no_config_records(caplog)) == 1

    def test_explicit_config_logs_nothing(self, tmp_path, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.domain.config")
        domain = Domain(
            name="Test",
            root_path=str(tmp_path),
            config={"databases": {"default": {"provider": "memory"}}},
        )

        domain.init(traverse=False)

        assert _no_config_records(caplog) == []

    def test_config_file_present_logs_nothing(self, tmp_path, caplog):
        (tmp_path / "domain.toml").write_text('[custom]\nFOO = "bar"\n')
        caplog.set_level(logging.DEBUG, logger="protean.domain.config")
        domain = Domain(name="Test", root_path=str(tmp_path))
        assert domain.config["custom"]["FOO"] == "bar"

        domain.init(traverse=False)

        assert _no_config_records(caplog) == []


class TestLoadingDefaults:
    def test_that_config_is_loaded_from_dict(self):
        from protean.domain.config import _default_config

        config_dict = _default_config()
        config_dict["custom"] = {"FOO": "bar", "qux": "quux"}
        config = Config2.load_from_dict(config_dict)
        assert config["databases"]["default"]["provider"] == "memory"
        assert config["custom"]["FOO"] == "bar"
        assert config["custom"]["qux"] == "quux"

    def test_that_config_defaults_when_none_passed(self):
        # Omitting the argument (or passing ``None``) falls back to the
        # default config rather than a mutable import-time default.
        config = Config2.load_from_dict()
        assert config["databases"]["default"]["provider"] == "memory"


class TestASectionThatIsNotATable:
    @pytest.mark.parametrize("value", ['"x"', "7", "false", '""', "[]"])
    def test_an_environment_section_raises(self, tmp_path, monkeypatch, value):
        monkeypatch.setenv("PROTEAN_ENV", "prod")
        (tmp_path / "domain.toml").write_text(f"prod = {value}\n", encoding="utf-8")

        with pytest.raises(ConfigurationError, match=r"\[prod\] must be a table"):
            Config2.load_from_path(str(tmp_path))

    @pytest.mark.parametrize("load", [Config2.load_from_dict, Config2().from_object])
    def test_an_environment_section_in_a_dict_raises(self, monkeypatch, load):
        monkeypatch.setenv("PROTEAN_ENV", "prod")

        with pytest.raises(ConfigurationError, match=r"\[prod\] must be a table"):
            load({"prod": "x"})

    def test_an_environment_section_of_another_environment_is_not_read(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("PROTEAN_ENV", "staging")
        (tmp_path / "domain.toml").write_text('prod = "x"\n', encoding="utf-8")

        config = Config2.load_from_path(str(tmp_path))

        assert config["identity_type"] == "string"

    @pytest.mark.parametrize(
        ("text", "section"),
        [("tool = 1\n", "tool"), ('[tool]\nprotean = "x"\n', "tool.protean")],
    )
    def test_a_pyproject_section_raises(self, tmp_path, text, section):
        (tmp_path / "pyproject.toml").write_text(text, encoding="utf-8")

        with pytest.raises(ConfigurationError, match=rf"\[{section}\] must be a table"):
            Config2.load_from_path(str(tmp_path))


class TestAnEnvironmentNamedAfterASetting:
    @pytest.mark.no_test_domain
    def test_a_domain_loads_the_setting_and_the_rest_of_the_file(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        (tmp_path / "domain.toml").write_text(
            'testing = true\n\n[databases.default]\nprovider = "sqlite"\n',
            encoding="utf-8",
        )

        domain = Domain(name="Test", root_path=str(tmp_path))

        assert domain.config["testing"] is True
        assert domain.config["databases"]["default"]["provider"] == "sqlite"

    @pytest.mark.parametrize("name", ["testing", "debug", "secret_key"])
    @pytest.mark.parametrize(
        ("text", "value"), [("true", True), ("false", False), ('""', ""), ('"x"', "x")]
    )
    def test_a_file_value_is_the_setting(
        self, tmp_path, monkeypatch, name, text, value
    ):
        monkeypatch.setenv("PROTEAN_ENV", name)
        (tmp_path / "domain.toml").write_text(f"{name} = {text}\n", encoding="utf-8")

        assert Config2.load_from_path(str(tmp_path))[name] == value

    @pytest.mark.parametrize(
        ("name", "text", "value"),
        [("command_processing", '"sync"', "sync"), ("snapshot_threshold", "5", 5)],
    )
    def test_a_file_value_replaces_a_default_that_is_set(
        self, tmp_path, monkeypatch, name, text, value
    ):
        monkeypatch.setenv("PROTEAN_ENV", name)
        (tmp_path / "domain.toml").write_text(f"{name} = {text}\n", encoding="utf-8")

        assert Config2.load_from_path(str(tmp_path))[name] == value

    def test_a_dict_value_is_the_setting(self, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")

        assert Config2.load_from_dict({"testing": True})["testing"] is True

    def test_an_object_value_is_the_setting(self, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        config = Config2()

        config.from_object({"testing": True})

        assert config["testing"] is True

    def test_the_defaults_load(self, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")

        config = Config2.load_from_dict()

        assert config["testing"] is None
        assert config["databases"]["default"]["provider"] == "memory"

    def test_a_variable_in_the_setting_is_replaced(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "secret_key")
        monkeypatch.setenv("SHOP_SECRET", "s3cret")
        (tmp_path / "domain.toml").write_text(
            'secret_key = "${SHOP_SECRET}"\n', encoding="utf-8"
        )

        assert Config2.load_from_path(str(tmp_path))["secret_key"] == "s3cret"

    def test_a_table_applies_as_an_overlay(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "testing")
        (tmp_path / "domain.toml").write_text(
            'command_processing = "async"\n\n[testing]\ncommand_processing = "sync"\n',
            encoding="utf-8",
        )

        config = Config2.load_from_path(str(tmp_path))

        assert config["command_processing"] == "sync"

    @pytest.mark.parametrize("value", ["true", "false", '""'])
    def test_a_setting_that_is_a_table_by_default_raises(
        self, tmp_path, monkeypatch, value
    ):
        monkeypatch.setenv("PROTEAN_ENV", "lint")
        (tmp_path / "domain.toml").write_text(f"lint = {value}\n", encoding="utf-8")

        with pytest.raises(ConfigurationError, match=r"\[lint\] must be a table"):
            Config2.load_from_path(str(tmp_path))


def test_that_config_is_loaded_from_1st_parent_folder_of_path():
    change_working_directory_to("test22")

    domain = derive_domain("src/publishing/domain22")
    assert domain.config["custom"]["foo"] == "corge"


def test_that_config_is_loaded_from_2nd_parent_folder_of_path():
    change_working_directory_to("test23")

    domain = derive_domain("src/publishing/domain23")
    assert domain.config["custom"]["foo"] == "grault"


def test_that_config_is_loaded_from_a_sub_context_in_pyproject_toml():
    change_working_directory_to("test24")

    domain = derive_domain("src/publishing/domain24")
    assert domain.config["custom"]["foo"] == "garply"

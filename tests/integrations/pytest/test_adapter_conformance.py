import importlib
import shutil
import subprocess
import sys
import warnings
from importlib import metadata
from pathlib import Path
from unittest import mock

import pytest

from protean._deprecation import RemovedInProtean021Warning
from protean.integrations.pytest import adapter_conformance
from protean.integrations.pytest.adapter_conformance import (
    BUILTIN_DB_CONFIGS,
    MARKER_TO_CAPABILITY,
    pytest_addoption,
    pytest_collection_modifyitems,
    pytest_configure,
    resolve_db_config,
)
from protean.port.database import DatabaseCapabilities
from tests.shared import module_unavailable

# The opt-in the conformance reference page shows, read from the file the page
# includes so the page and these tests cannot drift apart.
DOCS_OPT_IN = (
    Path(__file__).parents[3]
    / "docs_src/reference/testing/conformance/opt_in/conftest.py"
).read_text()


class TestDeprecation:
    def test_importing_the_plugin_warns_once_naming_the_removal_version(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            importlib.reload(adapter_conformance)

        deprecations = [
            w for w in caught if issubclass(w.category, RemovedInProtean021Warning)
        ]
        assert len(deprecations) == 1
        message = str(deprecations[0].message)
        assert message.startswith(
            "protean.integrations.pytest.adapter_conformance is deprecated."
        )
        assert "protean test test-adapter --provider <name>" in message
        assert message.endswith("Will be removed in v0.21.0.")


class TestOptionRegistration:
    def test_all_options_registered(self):
        parser = mock.MagicMock()
        group = mock.MagicMock()
        parser.getgroup.return_value = group

        pytest_addoption(parser)

        parser.getgroup.assert_called_once_with(
            "protean-conformance", "Protean adapter conformance"
        )
        option_names = [call.args[0] for call in group.addoption.call_args_list]
        assert "--db" in option_names
        assert "--db-provider" in option_names
        assert "--db-uri" in option_names
        assert "--db-extra" in option_names

    def test_db_option_conflict_handled(self):
        """``tests/conftest.py`` also defines ``--db``, so the hook ignores the ValueError from ``addoption``."""
        parser = mock.MagicMock()
        group = mock.MagicMock()
        group.addoption.side_effect = [
            ValueError("already defined"),
            None,
            None,
            None,
        ]
        parser.getgroup.return_value = group

        pytest_addoption(parser)

        # The hook still adds the other three options after the ``--db`` clash.
        assert group.addoption.call_count == 4

    def test_db_default_is_memory(self):
        parser = mock.MagicMock()
        group = mock.MagicMock()
        parser.getgroup.return_value = group

        pytest_addoption(parser)

        db_call = group.addoption.call_args_list[0]
        assert db_call.kwargs["default"] == "MEMORY"


class TestMarkerRegistration:
    def test_capability_markers_registered(self):
        config = mock.MagicMock()

        pytest_configure(config)

        marker_calls = [call.args[1] for call in config.addinivalue_line.call_args_list]
        for marker_name in MARKER_TO_CAPABILITY:
            assert any(marker_name in m for m in marker_calls)

    def test_database_marker_registered(self):
        config = mock.MagicMock()

        pytest_configure(config)

        marker_calls = [call.args[1] for call in config.addinivalue_line.call_args_list]
        assert any("database" in m for m in marker_calls)

    def test_no_test_domain_marker_registered(self):
        config = mock.MagicMock()

        pytest_configure(config)

        marker_calls = [call.args[1] for call in config.addinivalue_line.call_args_list]
        assert any("no_test_domain" in m for m in marker_calls)


class TestBuiltinDbConfigs:
    def test_every_builtin_provider_has_a_config(self):
        """Read the providers from Protean's entry points, because a hand-written list misses a new provider.

        A provider with no config falls through to ``{"provider": <key>}`` with no
        ``database_uri``, and ``Domain.init()`` cannot reach a server. MySQL shipped
        that way. A third-party provider ships its own config, so the test reads the
        entry points of the ``protean`` distribution only.
        """
        registered = {
            ep.name
            for ep in metadata.distribution("protean").entry_points.select(
                group="protean.databases"
            )
        }
        configured = {config["provider"] for config in BUILTIN_DB_CONFIGS.values()}

        assert registered <= configured, (
            f"No conformance config for {sorted(registered - configured)}. "
            f"Add one to BUILTIN_DB_CONFIGS."
        )

    def test_every_server_backed_config_names_a_uri(self):
        """The memory provider is the only one that needs no server."""
        for key, config in BUILTIN_DB_CONFIGS.items():
            if config["provider"] == "memory":
                continue
            assert config.get("database_uri"), f"{key} config has no database_uri"

    def test_a_third_party_provider_needs_no_builtin_config(
        self, tmp_path, monkeypatch
    ):
        """``protean.databases`` is a public extension point, so an installed external adapter passes the check above."""
        dist = tmp_path / "acme_protean_db-1.0.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: acme-protean-db\nVersion: 1.0\n",
            encoding="utf-8",
        )
        (dist / "entry_points.txt").write_text(
            "[protean.databases]\nacmedb = acme_protean_db:register\n",
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        metadata.MetadataPathFinder.invalidate_caches()

        assert "acmedb" in {
            ep.name for ep in metadata.entry_points().select(group="protean.databases")
        }
        self.test_every_builtin_provider_has_a_config()

    def test_both_mysql_servers_are_keyed_separately(self):
        """SQLAlchemy reports a different dialect name for MySQL and MariaDB, so each needs its own key and URI."""
        assert BUILTIN_DB_CONFIGS["MYSQL"]["provider"] == "mysql"
        assert BUILTIN_DB_CONFIGS["MARIADB"]["provider"] == "mysql"
        assert (
            BUILTIN_DB_CONFIGS["MYSQL"]["database_uri"]
            != BUILTIN_DB_CONFIGS["MARIADB"]["database_uri"]
        )

    def test_each_config_has_provider_key(self):
        for key, config in BUILTIN_DB_CONFIGS.items():
            assert "provider" in config, f"{key} config missing 'provider'"

    def test_memory_is_minimal(self):
        assert BUILTIN_DB_CONFIGS["MEMORY"] == {"provider": "memory"}

    def test_configs_use_default_ports_without_the_test_tree(self):
        """A downstream install has no ``tests.shared``, so each built-in config uses its server's default port."""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RemovedInProtean021Warning)
                with module_unavailable("tests.shared"):
                    importlib.reload(adapter_conformance)
            configs = adapter_conformance.BUILTIN_DB_CONFIGS
        finally:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RemovedInProtean021Warning)
                importlib.reload(adapter_conformance)

        assert configs["POSTGRESQL"]["database_uri"] == (
            "postgresql://postgres:postgres@localhost:5432/postgres"
        )
        assert configs["MYSQL"]["database_uri"] == (
            "mysql+pymysql://root:protean@localhost:3306/protean"
        )
        assert configs["ELASTICSEARCH"]["database_uri"] == {"hosts": ["localhost"]}


class TestMarkerToCapability:
    def test_all_expected_markers_present(self):
        expected = {
            "basic_storage",
            "transactional",
            "atomic_transactions",
            "raw_queries",
            "schema_management",
            "native_json",
            "native_array",
        }
        assert set(MARKER_TO_CAPABILITY.keys()) == expected

    def test_basic_storage_maps_to_composite(self):
        assert (
            MARKER_TO_CAPABILITY["basic_storage"] == DatabaseCapabilities.BASIC_STORAGE
        )

    def test_transactional_maps_to_both_flags(self):
        caps = MARKER_TO_CAPABILITY["transactional"]
        assert DatabaseCapabilities.TRANSACTIONS in caps
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS in caps


class TestResolveDbConfig:
    def test_builtin_memory(self):
        result = resolve_db_config(db_key="MEMORY")
        assert result == {"provider": "memory"}

    def test_builtin_postgresql(self):
        result = resolve_db_config(db_key="POSTGRESQL")
        assert result["provider"] == "postgresql"
        assert "database_uri" in result

    def test_custom_provider_takes_priority(self):
        result = resolve_db_config(
            db_key="MEMORY",
            db_provider="dynamodb",
            db_uri="dynamodb://localhost:8000",
        )
        assert result == {
            "provider": "dynamodb",
            "database_uri": "dynamodb://localhost:8000",
        }

    def test_custom_provider_with_extras(self):
        result = resolve_db_config(
            db_provider="dynamodb",
            db_extra='{"region": "us-east-1", "pool_size": 5}',
        )
        assert result["provider"] == "dynamodb"
        assert result["region"] == "us-east-1"
        assert result["pool_size"] == 5

    def test_custom_provider_without_uri(self):
        result = resolve_db_config(db_provider="dynamodb")
        assert result == {"provider": "dynamodb"}

    def test_unknown_db_key_becomes_provider_name(self):
        result = resolve_db_config(db_key="DYNAMODB")
        assert result == {"provider": "dynamodb"}


class TestCollectionModifyItems:
    def _make_item(self, markers: list[str] | None = None) -> mock.MagicMock:
        item = mock.MagicMock(spec=["fixturenames", "get_closest_marker"])
        item.fixturenames = []
        markers = markers or []

        def get_closest_marker(name):
            if name in markers:
                return mock.MagicMock()
            return None

        item.get_closest_marker = get_closest_marker
        return item

    def test_db_fixture_injected_for_basic_storage(self):
        item = self._make_item(markers=["basic_storage"])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        assert "db" in item.fixturenames

    def test_db_fixture_injected_for_database_marker(self):
        item = self._make_item(markers=["database"])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        assert "db" in item.fixturenames

    def test_db_fixture_not_injected_for_unmarked(self):
        item = self._make_item(markers=[])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        assert "db" not in item.fixturenames

    def test_db_fixture_not_duplicated(self):
        item = self._make_item(markers=["basic_storage"])
        item.fixturenames = ["db"]
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        assert item.fixturenames.count("db") == 1

    def test_capability_annotated_on_item(self):
        """The skip fixture reads the capability that the hook stores on the item."""
        item = self._make_item(markers=["native_json"])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        marker_name, caps = item._database_required_capability
        assert marker_name == "native_json"
        assert caps == DatabaseCapabilities.NATIVE_JSON

    def test_transactional_capability_annotation(self):
        item = self._make_item(markers=["transactional"])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        marker_name, caps = item._database_required_capability
        assert marker_name == "transactional"
        assert DatabaseCapabilities.TRANSACTIONS in caps
        assert DatabaseCapabilities.SIMULATED_TRANSACTIONS in caps

    def test_no_annotation_for_unmarked(self):
        item = self._make_item(markers=[])
        config = mock.MagicMock()

        pytest_collection_modifyitems(config, [item])

        assert not hasattr(item, "_database_required_capability")


# Test files in the form the deprecated plugin selects: gated on its capability
# markers. The repository's database suite gates on ``requires`` markers, which
# the plugin does not read. They are strings because ``--strict-markers`` fails
# the import of a module here that applies ``native_json``, which only the
# plugin registers.
_PERSON = """
import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Integer, String


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    age: Integer(default=21)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)
"""

PLUGIN_TEST_FILES = {
    "test_crud.py": _PERSON
    + """

@pytest.mark.basic_storage
class TestCrud:
    def test_create_and_get(self, test_domain):
        person = Person(first_name="John")
        test_domain.repository_for(Person).add(person)
        assert test_domain.repository_for(Person).get(person.id).first_name == "John"
""",
    "test_transactions.py": _PERSON
    + """

@pytest.mark.transactional
class TestTransactions:
    def test_commit(self, test_domain):
        person = Person(first_name="John")
        with UnitOfWork():
            test_domain.repository_for(Person).add(person)
        assert test_domain.repository_for(Person).get(person.id).first_name == "John"
""",
    "test_native_json.py": _PERSON
    + """

@pytest.mark.native_json
class TestNativeJson:
    def test_never_runs_on_memory(self, test_domain):
        assert False
""",
}


@pytest.mark.no_test_domain
class TestConformancePluginIntegration:
    """Run the conformance plugin in a separate pytest process.

    Each test writes one file of ``PLUGIN_TEST_FILES`` and a conftest that loads
    the plugin into a temporary directory. It runs pytest there under an empty
    ini file. In this repository, the file would load the repository's own
    conftest. That conftest defines the same fixtures, and the plugin would
    never run.
    """

    def _run_pytest_subprocess(
        self,
        tmp_path: Path,
        conftest_content: str,
        test_file: str,
        extra_args: list[str],
    ) -> subprocess.CompletedProcess[str]:
        (tmp_path / "conftest.py").write_text(conftest_content)
        (tmp_path / "pytest.ini").write_text("[pytest]\n")
        (tmp_path / test_file).write_text(PLUGIN_TEST_FILES[test_file])

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            "pytest.ini",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            "--tb=short",
            "-q",
            "-rs",
            test_file,
            *extra_args,
        ]
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(tmp_path),
            timeout=60,
            check=False,
        )

    def test_plugin_runs_basic_storage_tests(self, tmp_path: Path):
        result = self._run_pytest_subprocess(
            tmp_path,
            DOCS_OPT_IN,
            "test_crud.py",
            ["--db=MEMORY", "-m", "basic_storage"],
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "passed" in result.stdout

    def test_plugin_skips_unsupported_capabilities(self, tmp_path: Path):
        result = self._run_pytest_subprocess(
            tmp_path, DOCS_OPT_IN, "test_native_json.py", ["--db=MEMORY"]
        )
        # Memory lacks NATIVE_JSON, so every test skips and none runs
        assert result.returncode == 0, result.stdout + result.stderr
        assert (
            "(MemoryDatabase) lacks required capability: native_json" in result.stdout
        )
        assert "passed" not in result.stdout
        assert "failed" not in result.stdout

    def test_plugin_runs_transactional_tests_on_simulated_transactions(
        self, tmp_path: Path
    ):
        """Memory declares only SIMULATED_TRANSACTIONS, and that is enough."""
        result = self._run_pytest_subprocess(
            tmp_path,
            DOCS_OPT_IN,
            "test_transactions.py",
            ["--db=MEMORY", "-m", "transactional"],
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "passed" in result.stdout
        assert "lacks transaction support" not in result.stdout

    def test_plugin_skips_transactional_tests_without_any_transactions(
        self, tmp_path: Path
    ):
        conftest = (
            DOCS_OPT_IN
            + """
import pytest

from protean.adapters.database.memory import MemoryDatabase
from protean.infra.registry import databases
from protean.port.database import DatabaseCapabilities


class NoTransactionsProvider(MemoryDatabase):
    @property
    def capabilities(self):
        return DatabaseCapabilities.BASIC_STORAGE


databases.register("no_transactions", "conftest.NoTransactionsProvider")


@pytest.fixture(scope="session")
def db_config():
    return {"provider": "no_transactions"}
"""
        )
        result = self._run_pytest_subprocess(
            tmp_path, conftest, "test_transactions.py", ["-m", "transactional"]
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert (
            "(NoTransactionsProvider) lacks transaction support (real or simulated)"
            in result.stdout
        )
        assert "passed" not in result.stdout
        assert "failed" not in result.stdout

    def test_plugin_skips_tests_when_provider_has_part_of_a_marker(
        self, tmp_path: Path
    ):
        conftest = (
            DOCS_OPT_IN
            + """
import pytest

from protean.adapters.database.memory import MemoryDatabase
from protean.infra.registry import databases
from protean.port.database import DatabaseCapabilities


class PartialStorageProvider(MemoryDatabase):
    @property
    def capabilities(self):
        return DatabaseCapabilities.CRUD | DatabaseCapabilities.FILTER


databases.register("partial_storage", "conftest.PartialStorageProvider")


@pytest.fixture(scope="session")
def db_config():
    return {"provider": "partial_storage"}
"""
        )
        result = self._run_pytest_subprocess(
            tmp_path, conftest, "test_crud.py", ["-m", "basic_storage"]
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert (
            "(PartialStorageProvider) lacks required capability: basic_storage"
            in result.stdout
        )
        assert "passed" not in result.stdout
        assert "failed" not in result.stdout

    def test_plugin_works_with_user_overridden_db_config(self, tmp_path: Path):
        conftest = (
            DOCS_OPT_IN
            + """
import pytest

@pytest.fixture(scope="session")
def db_config():
    return {"provider": "memory"}
"""
        )
        result = self._run_pytest_subprocess(
            tmp_path, conftest, "test_crud.py", ["-m", "basic_storage"]
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "passed" in result.stdout


class TestEachTestDomainReleasesItsClasses:
    def test_two_tests_register_one_aggregate(self, tmp_path: Path):
        (tmp_path / "conftest.py").write_text(DOCS_OPT_IN)
        (tmp_path / "pytest.ini").write_text("[pytest]\n")
        shutil.copy(
            Path(__file__).parent / "support/register_one_aggregate_twice.py",
            tmp_path / "test_register_twice.py",
        )

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-c",
                "pytest.ini",
                "-p",
                "no:cacheprovider",
                "-p",
                "no:randomly",
                "-q",
                "test_register_twice.py",
                "--db=MEMORY",
            ],
            capture_output=True,
            text=True,
            cwd=str(tmp_path),
            timeout=60,
            check=False,
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert "2 passed" in result.stdout

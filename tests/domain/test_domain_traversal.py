import importlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from protean import Domain
from protean.utils.domain_discovery import derive_domain
from tests.shared import change_working_directory_to, close_support_domains


def _purge_test_modules(*prefixes: str) -> None:
    """Remove cached test-domain modules from ``sys.modules``.

    Python caches the modules a test imports from ``tests/support/domains/``. A
    later test that imports the same module name, possibly from another
    directory, would otherwise get the stale cached module.
    """
    to_delete = [
        name
        for name in sys.modules
        if any(name.startswith(p) or name == p for p in prefixes)
    ]
    for name in to_delete:
        del sys.modules[name]


class TestDomainTraversal:
    # ``Domain._traverse()`` registers modules under a short relative name
    # (``test7.post7``), so the purge covers that name and the full package path
    # (``tests.support.domains.test7.post7``). The short package (``test7``)
    # goes too, because it keeps its submodules, and their classes, alive.
    _MODULE_PREFIXES = (
        "tests.support.domains.test6",
        "tests.support.domains.test7",
        "tests.support.domains.test13",
        "test6",
        "test7",
        "test13",
    )

    @pytest.fixture(autouse=True)
    def clean_modules(self):
        close_support_domains()
        _purge_test_modules(*self._MODULE_PREFIXES)
        yield
        close_support_domains()
        _purge_test_modules(*self._MODULE_PREFIXES)

    @pytest.mark.no_test_domain
    def test_loading_domain_without_init(self):
        from tests.support.domains.test6 import publishing6

        assert publishing6.domain is not None
        assert len(publishing6.domain.registry.aggregates) == 0

    @pytest.mark.no_test_domain
    def test_loading_domain_with_init(self, tmp_path, monkeypatch):
        # The test loads a copy of test7 from its own folder. A closed test7
        # domain from an earlier test stays alive with its classes, and folder
        # assignment would give its ``Article`` to a domain that claims the
        # shared folder.
        shutil.copytree(
            Path(__file__).parent.parent / "support" / "domains" / "test7",
            tmp_path / "test7",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        publishing7 = importlib.import_module("test7.publishing7")

        assert publishing7.domain is not None
        try:
            publishing7.domain.init()
            # Post comes from traversal, and Article from publishing7.py.
            assert set(publishing7.domain.registry.aggregates) == {
                "test7.publishing7.Article",
                "test7.post7.Post",
            }
        finally:
            publishing7.domain.close()

    @pytest.mark.no_test_domain
    def test_loading_nested_domain_with_init(self):
        from tests.support.domains.test13 import publishing13

        assert publishing13.domain is not None
        publishing13.domain.init()
        assert len(publishing13.domain.registry.aggregates) == 2


@pytest.mark.no_test_domain
class TestMultiFolderStructureTraversal:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()

        _purge_test_modules("publishing20", "publishing21", "test20", "test21")

        yield

        _purge_test_modules("publishing20", "publishing21", "test20", "test21")
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_all_elements_in_nested_structure_are_registered(self):
        change_working_directory_to("test20")

        domain = derive_domain("publishing20:publishing")
        assert domain is not None
        assert domain.name == "Publishing20"

        domain.init()
        assert len(domain.registry.aggregates) == 2

    def test_elements_in_folder_with_their_own_toml_are_ignored(self):
        change_working_directory_to("test21")

        domain = derive_domain("publishing21:publishing")
        assert domain is not None
        assert domain.name == "Publishing21"

        domain.init()
        assert len(domain.registry.aggregates) == 1


@pytest.mark.no_test_domain
@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="chmod does not lock a folder for root or on Windows",
)
class TestUnreadableFolder:
    @pytest.fixture
    def shop(self, tmp_path):
        root = tmp_path / "unreadable_shop"
        (root / "orders").mkdir(parents=True)
        shutil.copyfile(
            Path(__file__).parent.parent
            / "support"
            / "folder_trees"
            / "skips"
            / "plain_aggregate.py",
            root / "orders" / "models.py",
        )
        yield root
        root.chmod(0o755)
        for path in root.iterdir():
            path.chmod(0o755)
        _purge_test_modules("unreadable_shop")

    @pytest.fixture
    def domain(self, shop):
        domain = Domain(root_path=str(shop), name="Shop")
        yield domain
        domain.close()

    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    def test_init_raises_until_the_permissions_are_corrected(self, shop, domain, mode):
        (shop / "orders").chmod(mode)

        with pytest.raises(PermissionError) as exc:
            domain.init()

        message = str(exc.value)
        assert str(shop / "orders") in message
        assert "Correct the permissions" in message
        assert "move the folder out of the domain folder" in message
        assert "start its name with '.'" in message

        (shop / "orders").chmod(0o755)
        domain.init()

        assert list(domain.registry.aggregates) == [
            "unreadable_shop.orders.models.Stray"
        ]

    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    @pytest.mark.parametrize("call", ["init", "check"])
    def test_an_unreadable_domain_folder_raises(self, shop, domain, call, mode):
        shop.chmod(mode)

        with pytest.raises(PermissionError) as exc:
            getattr(domain, call)()

        assert exc.value.filename == str(shop)
        assert "Correct the permissions" in str(exc.value)

    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    @pytest.mark.parametrize("call", ["init", "check"])
    def test_a_root_path_that_names_a_file_raises_for_its_unreadable_folder(
        self, shop, call, mode
    ):
        (shop / "shop.py").touch()
        domain = Domain(root_path=str(shop / "shop.py"), name="Shop")
        shop.chmod(mode)

        with pytest.raises(PermissionError) as exc:
            getattr(domain, call)()

        assert exc.value.filename == str(shop)
        assert "Correct the permissions" in str(exc.value)
        domain.close()

    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    @pytest.mark.parametrize("call", ["init", "check"])
    def test_a_folder_above_the_domain_folder_that_cannot_be_searched_raises(
        self, shop, call, mode
    ):
        domain = Domain(root_path=str(shop / "orders"), name="Orders")
        shop.chmod(mode)

        with pytest.raises(PermissionError) as exc:
            getattr(domain, call)()

        assert exc.value.filename == str(shop)
        assert "Correct the permissions" in str(exc.value)
        domain.close()

    @pytest.mark.parametrize("call", ["init", "check"])
    def test_a_root_path_that_leaves_a_locked_folder_raises(self, shop, call):
        locked = shop / "locked"
        locked.mkdir()
        domain = Domain(root_path=str(locked / ".." / "orders"), name="Orders")
        locked.chmod(0o000)

        with pytest.raises(PermissionError) as exc:
            getattr(domain, call)()

        assert exc.value.filename == str(locked)
        assert "Correct the permissions" in str(exc.value)
        domain.close()

    def test_init_without_traverse_reads_no_folder(self, shop, domain):
        (shop / "orders").chmod(0o000)

        domain.init(traverse=False)

        assert list(domain.registry.aggregates) == []

    def test_check_raises_for_an_unreadable_subfolder(self, shop, domain):
        (shop / "orders").chmod(0o444)

        with pytest.raises(PermissionError) as exc:
            domain.check()

        assert exc.value.filename == str(shop / "orders")

    def test_init_skips_an_unreadable_folder_whose_name_starts_with_a_dot(
        self, shop, domain
    ):
        (shop / ".data").mkdir(mode=0o000)

        domain.init()

        assert list(domain.registry.aggregates) == [
            "unreadable_shop.orders.models.Stray"
        ]


@pytest.mark.no_test_domain
def test_is_domain_file_nonexistent_path():
    from protean import Domain

    domain = Domain()

    non_existent_path = "/path/that/definitely/does/not/exist.py"

    result = domain._is_domain_file(non_existent_path)
    assert result is False


@pytest.mark.no_test_domain
def test_traverse_with_file_path():
    with tempfile.NamedTemporaryFile(suffix=".py") as temp_file:
        domain = Domain(root_path=temp_file.name)

        assert Path(domain.root_path).is_file()

        # The patches keep _traverse from importing real files.
        with (
            patch("os.listdir") as mock_listdir,
            patch("importlib.util.spec_from_file_location"),
        ):
            mock_listdir.return_value = []

            domain._traverse()

            parent_dir = str(Path(temp_file.name).parent)
            mock_listdir.assert_called_with(parent_dir)

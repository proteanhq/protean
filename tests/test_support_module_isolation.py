"""No support domain module stays in ``sys.modules`` after the test that imported it.

The ``_forget_support_modules`` fixture in ``tests/conftest.py`` removes them at
teardown, so a pair of tests checks it: the first imports a module, and the second
finds it gone. The second skips when the first did not run in the same process.
"""

import importlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

from protean.utils.domain_discovery import derive_domain
from tests.shared import (
    SUPPORT_DOMAINS,
    change_working_directory_to,
    close_support_domains,
    forget_support_modules,
)

pytestmark = pytest.mark.no_test_domain

TEST10 = SUPPORT_DOMAINS / "test10" / "domain.py"

# The first test of the pair stores the module it loaded here.
_stash: dict[str, ModuleType] = {}


@pytest.fixture(autouse=True)
def _restore_path_and_domains(monkeypatch):
    monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield
    close_support_domains()


def _loads_test10() -> bool:
    module = sys.modules.get("domain")
    return module is not None and Path(module.__file__).samefile(TEST10)


def test_a_test_can_import_a_support_domain():
    change_working_directory_to("test10")

    assert derive_domain() is not None
    assert _loads_test10()
    _stash["domain"] = sys.modules["domain"]


def test_the_support_domain_of_the_previous_test_is_gone(tmp_path, monkeypatch):
    if "domain" not in _stash:
        pytest.skip("the importing test did not run in this process")
    monkeypatch.chdir(tmp_path)

    assert "domain" not in sys.modules
    assert derive_domain() is None


def test_a_module_imported_before_the_test_is_kept():
    change_working_directory_to("test10")
    derive_domain()

    forget_support_modules(before=set(sys.modules))
    assert _loads_test10()

    forget_support_modules(before=set(sys.modules) - {"domain"})
    assert "domain" not in sys.modules


def test_a_module_in_a_folder_without_an_init_file_loads_again():
    before = set(sys.modules)
    change_working_directory_to("test3")
    first = derive_domain("nested.web")
    close_support_domains()

    forget_support_modules(before)

    assert not {"nested", "test3", "test3.nested"} & (sys.modules.keys() - before)
    assert derive_domain("nested.web") is not first


@pytest.mark.parametrize(
    ("folder", "missing", "left_behind"),
    [
        ("test2", "src.missing", "src"),
        ("test3", "test3.nested.missing", "test3.nested"),
    ],
)
def test_a_folder_without_an_init_file_is_removed_after_a_failed_import(
    folder, missing, left_behind
):
    before = set(sys.modules)
    change_working_directory_to(folder)
    sys.path.insert(0, str(SUPPORT_DOMAINS))
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(missing)
    assert left_behind in sys.modules

    forget_support_modules(before)

    assert not sys.modules.keys() - before


def test_a_module_imported_by_its_full_package_name_loads_again():
    before = set(sys.modules)
    from tests.support.domains.test6 import publishing6 as first

    close_support_domains()
    forget_support_modules(before)

    from tests.support.domains.test6 import publishing6 as second

    assert second is not first


def test_a_package_whose_parent_is_gone_is_kept():
    before = set(sys.modules)
    change_working_directory_to("test3")
    sys.path.insert(0, str(SUPPORT_DOMAINS))
    importlib.import_module("test3.nested")
    del sys.modules["test3"]

    forget_support_modules(before)

    assert sys.modules.pop("test3.nested", None) is not None

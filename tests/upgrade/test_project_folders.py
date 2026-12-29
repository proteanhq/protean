import sys
from pathlib import Path

import pytest

from protean.upgrade_rewrite import project as project_module
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import load_project
from tests.support.upgrade_cases import modules, write

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
DOMAIN = modules(TREES / "scan_lookups")["shop/domain.py"]
UNOWNED = DOMAIN.replace("Domain()", 'Domain(root_path="elsewhere")')


def _load(tmp_path: Path, files: dict[str, str]) -> Project:
    root = tmp_path / "project"
    write(root, files, None)
    return load_project(root)


def test_the_domain_of_the_deepest_folder_holds_a_file(tmp_path: Path) -> None:
    project = _load(
        tmp_path, {"shop/domain.py": DOMAIN, "shop/billing/domain.py": DOMAIN}
    )
    shop = project.root / "shop"

    [billing] = project.folder_domains(shop / "billing" / "invoice.py")
    [outer] = project.folder_domains(shop / "order.py")

    assert billing.file == shop / "billing" / "domain.py"
    assert outer.file == shop / "domain.py"


def test_a_skipped_folder_is_outside_the_domain_above_it(tmp_path: Path) -> None:
    project = _load(
        tmp_path,
        {"shop/domain.py": DOMAIN, "shop/env/pyvenv.cfg": "", "shop/env/order.py": ""},
    )

    assert project.folder_domains(project.root / "shop" / "env" / "order.py") == []


def test_a_domain_holds_a_file_deeper_than_the_recursion_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _load(tmp_path, {"shop/domain.py": DOMAIN})
    # The folders are not on disk, because macOS refuses a path this long.
    monkeypatch.setattr(project_module.folders, "holds_config", lambda path: False)
    deep = (project.root / "shop").joinpath(*["d"] * sys.getrecursionlimit())

    [shop] = project.folder_domains(deep / "order.py")

    assert shop.file == project.root / "shop" / "domain.py"


def test_unowned_domains_come_from_each_folder_above_a_file(tmp_path: Path) -> None:
    project = _load(
        tmp_path,
        {
            "shop/domain.py": UNOWNED,
            "shop/billing/domain.py": UNOWNED,
            "shop/other/domain.toml": "",
        },
    )
    shop = project.root / "shop"

    found = project.unowned_domains(shop / "billing" / "invoice.py")

    assert {info.file for info in found} == {
        shop / "domain.py",
        shop / "billing" / "domain.py",
    }
    assert project.unowned_domains(shop / "other" / "order.py") == []


def test_a_relative_import_resolves_from_its_own_package(tmp_path: Path) -> None:
    project = _load(tmp_path, {"sales/types.py": "", "billing/types.py": ""})

    for package in ("sales", "billing"):
        folder = project.root / package
        found = project.resolve_import(folder / "order.py", "types", 1)
        assert found == folder / "types.py"


@pytest.mark.parametrize("lookup", ["folder_domains", "unowned_domains"])
def test_a_folder_lookup_raises_before_the_domains_settle(
    tmp_path: Path, lookup: str
) -> None:
    project = Project(tmp_path, [])

    with pytest.raises(RuntimeError, match="not settled"):
        getattr(project, lookup)(tmp_path / "order.py")

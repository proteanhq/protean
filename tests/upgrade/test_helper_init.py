"""The folder of a domain that a project function initializes."""

import importlib
import shutil
from pathlib import Path

import pytest

from protean.upgrade_rewrite.project import FolderStatus
from protean.upgrade_rewrite.scope import load_project
from tests.support.upgrade_roles import upgrade

SOURCE = Path(__file__).parent / "source_trees" / "helper_init"


def _tree(root: Path, call: str, package: str = "helper_shop") -> Path:
    """Copy the package, with ``call`` as the statement that initializes the domain."""
    (root / "pyproject.toml").touch()
    folder = root / package
    shutil.copytree(SOURCE, folder, ignore=shutil.ignore_patterns("__pycache__"))
    orders = folder / "orders.py"
    text = orders.read_text()
    assert text.count("setup.start(shop)") == 1
    orders.write_text(text.replace("setup.start(shop)", call))
    return folder


def _status(folder: Path) -> FolderStatus:
    [domain] = load_project(folder).domains
    return domain.status


@pytest.mark.parametrize(
    "call",
    [
        "setup.start(shop)",
        "setup.start(domain=shop)",
        "begin(shop)",
        'setup.start_named("Store", domain=shop)',
        "def run():\n    begin(shop)",
        "setup.start_first(shop, None)",
        "setup.start_second(None, shop)",
        "setup.start_after(shop, 2)",
        "setup.start_typed(shop)",
        "from .setup import *\nstart(shop)",
        "from .stars import start\nstart(shop)",
        "from .guarded import start\nstart(shop)",
    ],
)
def test_a_domain_that_a_function_initializes_without_traversal_has_no_folder(
    tmp_path, call
):
    assert _status(_tree(tmp_path, call)) is FolderStatus.NONE


@pytest.mark.parametrize(
    "call",
    [
        "setup.start_with_folder(shop)",
        "setup.start_another(shop, make=print)",
        "setup.start_first(None, shop)",
        "setup.start_second(shop, None)",
        "setup.start(*[shop])",
        "setup.start()",
        "setup.missing(shop)",
        "def run(begin):\n    begin(shop)",
    ],
)
def test_a_domain_that_no_function_shows_to_skip_traversal_keeps_its_folder(
    tmp_path, call
):
    assert _status(_tree(tmp_path, call)) is FolderStatus.OWN


def test_modules_that_import_a_function_from_each_other_do_not_stop_the_command(
    tmp_path,
):
    folder = _tree(tmp_path, "from .one import start\nstart(shop)")
    (folder / "one.py").write_text("from .two import start\n")
    (folder / "two.py").write_text("from .one import start\n")

    assert _status(folder) is FolderStatus.OWN


@pytest.mark.parametrize(
    ("case", "call"),
    [
        ("module", "setup.start(shop)"),
        ("star", "from .stars import start\nstart(shop)"),
        ("guarded", "from .guarded import start\nstart(shop)"),
        ("overload", "setup.start_typed(shop)"),
    ],
)
def test_the_rewrite_keeps_the_registration_the_function_needs(
    tmp_path, monkeypatch, case, call
):
    package = f"helper_shop_{case}"
    folder = _tree(tmp_path, call, package)

    upgrade(folder)

    assert "shop.register(Order)" in (folder / "orders.py").read_text()
    monkeypatch.syspath_prepend(str(tmp_path))
    orders = importlib.import_module(f"{package}.orders")
    assert orders.Order in [
        record.cls for record in orders.shop.registry.aggregates.values()
    ]


def test_the_rewrite_deletes_the_registration_when_the_function_traverses(tmp_path):
    folder = _tree(tmp_path, "setup.start_with_folder(shop)")

    upgrade(folder)

    assert "shop.register(Order)" not in (folder / "orders.py").read_text()

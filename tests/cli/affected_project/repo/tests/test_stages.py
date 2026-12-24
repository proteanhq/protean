import multiprocessing
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import child
import pytest
import stages
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def street() -> str:
    return stages.open_street()


@pytest.fixture(scope="module")
def shop(street: str) -> Iterator[str]:
    (ROOT / "docs" / "shared.md").read_text(encoding="utf-8")
    yield stages.open_shop()
    stages.close_shop()


@pytest.fixture
def till() -> Iterator[str]:
    yield stages.open_till()
    stages.close_till()


def test_till(till: str) -> None:
    assert till == "open"


def test_first_in_shop(shop: str) -> None:
    assert shop == "open"


def test_second_in_shop(shop: str) -> None:
    assert shop == "open"


def test_no_fixture() -> None:
    pass


def test_subprocess() -> None:
    subprocess.run([sys.executable, "src/protean/child.py"], check=True, cwd=ROOT)


def test_hard_exit() -> None:
    cmd = [sys.executable, "src/protean/child.py", "--exit"]
    subprocess.run(cmd, check=True, cwd=ROOT)


def test_script_under_tests() -> None:
    subprocess.run([sys.executable, "tests/script.py"], check=True, cwd=ROOT)


def test_template() -> None:
    folder = ROOT / "src" / "protean"
    pages = Environment(loader=FileSystemLoader(folder), autoescape=True)
    page = pages.get_template("page.html").render(title="Shop")
    assert page == "<title>Shop</title>"


def test_fork_server() -> None:
    method = "forkserver" if sys.platform != "win32" else "spawn"
    process = multiprocessing.get_context(method).Process(
        target=child.run_in_child, args=(str(ROOT / "docs" / "page.md"),)
    )
    process.start()
    process.join()
    assert process.exitcode == 0

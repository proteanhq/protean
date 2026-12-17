"""Run the generate-test-scaffold assets as pytest projects in a child process and require them to pass.

``tests/dx/test_examples.py`` only imports each asset and initializes its
domain. Each scaffold is a small project: the package ``myapp`` holds the
domain in ``myapp/domain.py``, and ``tests/`` holds the tests and the conftest
of SKILL.md Step 7. One run copies each scaffold into an empty directory and
runs its ``tests/`` folder there with ``python -m pytest``, which puts that
directory on ``sys.path`` so ``myapp`` imports, as an installed package does. That
directory has no ``pyproject.toml``, no ``domain.toml`` and none of this
repository's ``conftest.py`` files, so the child runs under default
configuration. The protean pytest plugin still loads through its entry point,
as it does in a user's project.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import pytest

from protean import dx

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
ASSETS_DIR = PACK_ROOT / dx.SKILLS_DIR / "generate-test-scaffold" / "assets"

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the scaffolds are copied by path",
        allow_module_level=True,
    )

SCAFFOLDS = sorted(path for path in ASSETS_DIR.glob("scaffold_*") if path.is_dir())
SKILL_MD = ASSETS_DIR.parent / "SKILL.md"
SCAFFOLD_CHECKS = Path(__file__).parent / "scaffold_checks"

# Variables that would make the child run under a configuration other than the
# framework default.
_ISOLATED_VARS = (
    "PROTEAN_ENV",
    "DOMAIN_ROOT_PATH",
    "PYTEST_ADDOPTS",
    "PYTEST_PLUGINS",
)


@dataclass(frozen=True)
class Outcome:
    returncode: int
    passed: frozenset[str]
    not_passed: int
    output: str


def declared_tests(source: str) -> frozenset[str]:
    """Name the ``test_`` functions in ``source`` as ``Class.test`` or ``test``."""
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef):
            names.update(
                f"{node.name}.{member.name}"
                for member in node.body
                if isinstance(member, ast.FunctionDef)
                and member.name.startswith("test_")
            )
        elif isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            names.add(node.name)
    return frozenset(names)


def _case_name(case: ET.Element, module: str) -> str:
    """Turn a JUnit test case into ``Class.test`` or ``test``, without parameters."""
    owner = case.get("classname", "").rsplit(".", 1)[-1]
    name = re.sub(r"\[.*\]$", "", case.get("name", ""))
    return name if owner == module else f"{owner}.{name}"


def _run_pytest(workdir: Path, target: Path, module: str) -> Outcome:
    report = workdir / "report.xml"
    env = {k: v for k, v in os.environ.items() if k not in _ISOLATED_VARS}
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            f"--rootdir={workdir}",
            f"--junitxml={report}",
            str(target),
        ],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    passed = set()
    not_passed = 0
    if report.exists():
        for case in ET.parse(report).getroot().iter("testcase"):
            if any(child.tag in ("failure", "error", "skipped") for child in case):
                not_passed += 1
            else:
                passed.add(_case_name(case, module))
    return Outcome(
        returncode=completed.returncode,
        passed=frozenset(passed),
        not_passed=not_passed,
        output=completed.stdout + completed.stderr,
    )


def run_scaffold(scaffold: Path, workdir: Path) -> Outcome:
    """Copy the project ``scaffold`` into ``workdir`` and run pytest on its ``tests/``."""
    shutil.copytree(scaffold, workdir, dirs_exist_ok=True)
    (module,) = [path.stem for path in (workdir / "tests").glob("test_*.py")]
    return _run_pytest(workdir, workdir / "tests", module)


def _test_modules(scaffold: Path) -> list[Path]:
    return sorted((scaffold / "tests").glob("test_*.py"))


def step7_conftest() -> str:
    """Return the ``tests/conftest.py`` block that SKILL.md Step 7 teaches, without its two comment lines."""
    blocks = re.findall(
        r"```python\n(.*?)```", SKILL_MD.read_text(encoding="utf-8"), re.DOTALL
    )
    matches = [block for block in blocks if "# tests/conftest.py" in block]
    assert len(matches) == 1, "SKILL.md has no single tests/conftest.py block"
    return matches[0].replace("# fragment\n", "").replace("# tests/conftest.py\n", "")


def problems_for(scaffold: Path, outcome: Outcome) -> list[str]:
    """Return why ``outcome`` is not a clean pass of every test in ``scaffold``.

    The check matches the JUnit report by test name. That match fails a module
    that collects no tests and a test that pytest does not collect.
    """
    expected = frozenset().union(
        *(
            declared_tests(path.read_text(encoding="utf-8"))
            for path in _test_modules(scaffold)
        )
    )
    problems = []
    if not expected:
        problems.append(f"{scaffold.name} defines no test_ functions")
    if outcome.returncode != 0:
        problems.append(f"pytest exited {outcome.returncode}")
    if outcome.not_passed:
        problems.append(f"{outcome.not_passed} tests did not pass")
    if missing := sorted(expected - outcome.passed):
        problems.append(f"did not pass: {', '.join(missing)}")
    return problems


def test_scaffold_discovery_is_not_vacuous():
    assert [path.name for path in SCAFFOLDS] == [
        "scaffold_aggregate_unit",
        "scaffold_command_flow",
        "scaffold_event_driven_flow",
    ]


@pytest.mark.parametrize("scaffold", SCAFFOLDS, ids=lambda path: path.name)
def test_each_scaffold_is_a_project_with_a_package_and_tests(scaffold):
    name = scaffold.name.removeprefix("scaffold_")
    files = sorted(
        path.relative_to(scaffold).as_posix()
        for path in scaffold.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    assert files == [
        "myapp/__init__.py",
        "myapp/domain.py",
        "tests/conftest.py",
        f"tests/test_{name}.py",
    ]
    assert (scaffold / "myapp" / "__init__.py").read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("scaffold", SCAFFOLDS, ids=lambda path: path.name)
def test_scaffold_tests_import_from_the_package_and_declare_no_element(scaffold):
    (module,) = _test_modules(scaffold)
    tree = ast.parse(module.read_text(encoding="utf-8"))
    sources = {node.module for node in tree.body if isinstance(node, ast.ImportFrom)}
    assert "myapp.domain" in sources
    classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    assert classes, f"{module.name} groups no tests in a class"
    for node in classes:
        assert node.name.startswith("Test"), node.name
        assert not node.bases and not node.decorator_list, node.name


@pytest.mark.parametrize("scaffold", SCAFFOLDS, ids=lambda path: path.name)
def test_scaffold_conftest_is_the_step7_conftest(scaffold):
    conftest = scaffold / "tests" / "conftest.py"
    assert conftest.read_text(encoding="utf-8") == step7_conftest()


@pytest.mark.parametrize("scaffold", SCAFFOLDS, ids=lambda path: path.name)
def test_scaffold_tests_pass_under_default_config(scaffold, tmp_path):
    outcome = run_scaffold(scaffold, tmp_path)
    assert problems_for(scaffold, outcome) == [], outcome.output


def _calls(source: str) -> set[str]:
    """Name every function or method called in ``source``."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


def test_the_step7_conftest_sets_up_the_domain_with_domain_fixture():
    calls = _calls(step7_conftest())
    assert {"DomainFixture", "setup", "teardown", "domain_context"} <= calls
    assert "init" not in calls


def test_the_event_driven_scaffold_needs_the_conftest_sync_setting(tmp_path):
    # Without the conftest's "sync" settings, the event handler does not run
    # when the Order is persisted, so the cross-aggregate tests fail.
    scaffold = ASSETS_DIR / "scaffold_event_driven_flow"
    source = tmp_path / "source"
    shutil.copytree(scaffold, source)
    conftest = source / "tests" / "conftest.py"
    conftest.write_text(
        "\n".join(
            line
            for line in conftest.read_text(encoding="utf-8").splitlines()
            if '_processing"] = "sync"' not in line
        ),
        encoding="utf-8",
    )
    workdir = tmp_path / "run"
    workdir.mkdir()

    outcome = run_scaffold(source, workdir)

    assert outcome.returncode == 1
    assert outcome.not_passed == 2
    assert problems_for(source, outcome) == [
        "pytest exited 1",
        "2 tests did not pass",
        (
            "did not pass: "
            "TestCrossAggregateFlow.test_multiple_orders_accumulate_reservations, "
            "TestCrossAggregateFlow.test_order_placed_reserves_inventory"
        ),
    ]


def _synthetic(tmp_path: Path, name: str) -> tuple[Path, Path]:
    """Build a scaffold whose test module is ``scaffold_checks/<name>``, and a folder to run it."""
    scaffold = tmp_path / "source"
    shutil.copytree(ASSETS_DIR / "scaffold_aggregate_unit", scaffold)
    (module,) = _test_modules(scaffold)
    module.unlink()
    shutil.copy(SCAFFOLD_CHECKS / name, scaffold / "tests" / "test_synthetic.py")
    workdir = tmp_path / "run"
    workdir.mkdir()
    return scaffold, workdir


def test_a_failing_scaffold_test_is_reported(tmp_path):
    scaffold, workdir = _synthetic(tmp_path, "failing_test.py")
    outcome = run_scaffold(scaffold, workdir)
    assert problems_for(scaffold, outcome) == [
        "pytest exited 1",
        "1 tests did not pass",
        "did not pass: test_fails",
    ]


def test_a_scaffold_with_no_tests_is_reported(tmp_path):
    scaffold, workdir = _synthetic(tmp_path, "no_tests.py")
    outcome = run_scaffold(scaffold, workdir)
    assert problems_for(scaffold, outcome) == [
        "source defines no test_ functions",
        "pytest exited 5",
    ]


def test_declared_tests_reads_module_and_class_level_tests():
    source = (
        "def test_a(): pass\n"
        "def helper(): pass\n"
        "class TestX:\n"
        "    def test_b(self): pass\n"
        "    def setup(self): pass\n"
    )
    assert declared_tests(source) == {"test_a", "TestX.test_b"}


def test_an_uncollected_test_is_reported_even_when_the_count_matches(tmp_path):
    # Two passes from one parametrized test must not stand in for a class
    # pytest skips because it defines __init__.
    scaffold, workdir = _synthetic(tmp_path, "uncollected_test.py")
    outcome = run_scaffold(scaffold, workdir)
    assert outcome.passed == {"test_param"}
    assert problems_for(scaffold, outcome) == ["did not pass: TestB.test_b"]

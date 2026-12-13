"""Each tool, workflow and skill that names a Python version starts at the floor
that ``requires-python`` in ``pyproject.toml`` declares."""

import ast
import re
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]

_VERSION = re.compile(r"3\.(\d+)")


def _floor() -> tuple[int, int]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    match = re.fullmatch(r">=3\.(\d+)", pyproject["project"]["requires-python"])
    assert match, "requires-python is not of the form >=3.N"
    return (3, int(match.group(1)))


def _lowest(versions: list[str]) -> tuple[int, int]:
    assert versions, "no Python versions found"
    return min((3, int(_VERSION.fullmatch(v).group(1))) for v in versions)


def _ci_versions() -> list[str]:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    return re.findall(r'"python-version":"(3\.\d+)"', text)


def _nightly_versions() -> list[str]:
    text = (ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
    return re.findall(r'python-version:\s*"(3\.\d+)"', text)


def _nox_versions() -> list[str]:
    tree = ast.parse((ROOT / "noxfile.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "PYTHON_VERSIONS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    return []


def _pyright_versions() -> list[str]:
    text = (ROOT / "pyrightconfig.json").read_text(encoding="utf-8")
    return re.findall(r'"pythonVersion":\s*"(3\.\d+)"', text)


@pytest.mark.parametrize(
    "source",
    [_ci_versions, _nightly_versions, _nox_versions, _pyright_versions],
    ids=["ci", "nightly", "nox", "pyright"],
)
def test_lowest_version_is_the_floor(source):
    assert _lowest(source()) == _floor()


@pytest.mark.parametrize(
    "folder", ["src/protean/dx/pack/skills", "plugins/protean/skills"]
)
def test_every_skill_requires_the_floor(folder):
    skills = sorted((ROOT / folder).glob("*/SKILL.md"))
    assert skills, f"no skills under {folder}"

    floor = f"3.{_floor()[1]}"
    wrong = [
        str(p.relative_to(ROOT))
        for p in skills
        if re.findall(r"Requires Python (3\.\d+)\+", p.read_text(encoding="utf-8"))
        != [floor]
    ]
    assert not wrong, f"these skills do not say 'Requires Python {floor}+': {wrong}"
